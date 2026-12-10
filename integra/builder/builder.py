"""
Genie Console -- configure a channel genie from Slack, one step per message.

THREE RECIPES, ONE PYTHON STEP
    1. Trigger recipe   someone types "recipeconfig" -> call the function
                        recipe (async) with action = "start".
    2. Function recipe  runs main(input) from this file. Nothing else.
    3. Click recipe     a Slack button click whose action_id contains
                        "gc_console" -> call the function recipe with
                        action_id + payload_json. Every button's id carries
                        it (see ACTION_* below), so a new button needs no
                        change to the recipe's filter.

THE STEPS (each one is a Slack message in the setup thread)
    1. persona   pick one persona from a list            -> Submit
    2. projects  pick Workato projects (multi select)    -> Submit
                 100 per page (Slack's limit for one select); "My project
                 isn't listed" / "Previous" page through the rest, and picks
                 are saved to the row as you go so none are lost between pages.
                 The assets of every chosen project folder are fetched here
                 and stored as JSON in recipes / lookup_tables / data_tables.
                 The same loop finds each project's owner (see project_owner)
                 and stores {name, mention} on the project, so the genie is
                 handed who to tag with every question and needs no skill
    3. details   genie name, keyword, Slack channels, and what the genie should do
                                                         -> Next
    4. kb        attach a knowledge base? A name, a description and when the
                 genie should use it (the two texts are saved together as
                 the description, and Integra puts them in the genie's
                 instructions), then Create knowledge base or Skip. Create makes it through the
                 Workato API in the genie's folder and shows its name and ID;
                 it is attached to the genie on Confirm. Either button starts
                 Integra. An empty or refused Create re-renders the step with
                 the reason, and Skip still works.
                 Documents: when the kb_doc_detail input lists some, a dropdown
                 of them sits under the description. If any are picked, Create
                 doesn't start Integra: it returns call_kb_attach = true with
                 kb_id and selected_kb_file. The recipe attaches those documents
                 to the knowledge base itself (nothing here can), then calls this
                 step again with action = kb_attach_result, kb_attach_status =
                 success or failed and kb_attach_error. That is shown on the
                 knowledge base's line in Slack and Integra starts (call_forge). A
                 failure to attach never stops the build: the knowledge base is
                 just left empty.
                 The details step also asks which skills to create: "all actions" (every
                 skill Integra plans is built, up to MAX_SKILLS) or "let me choose": after the
                 plan the build pauses (call_forge stays false) and a dropdown of the planned
                 skills is posted; gc_console_skills_pick builds only the ticked ones.
    5. build     the step returns call_forge = true. The function recipe runs
                 "Assign task to genie" on Integra with forge_task_instructions,
                 then calls this step again with action = forge_result and
                 Integra's genie_id / skills_json / error. Integra reads the
                 projects, finds the objects they sync (quote, order, invoice)
                 and their IDs, builds read-only lookup skills and creates the
                 genie with them (forge_genie_job_description.md).
                 A failed job gets 10 automatic retries. After those, a failed
                 skill gets a red cross and the next skill runs. A plan or
                 genie creation failure shows the error and Try again.
    6. confirm   summary incl. the new genie, its skills and its knowledge
                 base -> Confirm / Cancel
                 Confirm attaches the knowledge base, starts the skill recipes
                 and then the genie itself
                 through the Workato API (a genie is created stopped, and AIRO
                 MCP has no tool to start one). It also makes sure the Slack app
                 is in each selected channel. The first is the primary channel and
                 the others link to the same genie. An app joins public channels
                 itself; a private one has to invite it.
MANAGING SKILLS LATER (the manage card)
    Add skills      copies the genie's row into a run row (key draft:add<timestamp>) and
                    starts the same Integra loop on it in mode add_skills: plan only what the
                    genie lacks, the person picks, build, attach (instructions untouched).
                    finish_add puts the new skills on the genie's own row and starts them.
    Remove skills   a dropdown of the genie's skills; the ticked ones are detached with
                    Workato's remove_skills API and their recipes stopped.
    Add to channel  choose another Slack channel shared by the manager and the app. A
                    genie_channel row links that channel to the existing Workato handle.
    Add or remove projects  refresh the projects, assets and owners used in Slack questions.
                    Manage attached lookup skills with Add skills and Remove skills.
    Add knowledge base   (only on a genie with none; input manage_kb = on | off, blank = on, off
                    hides the button). The same form as the setup's kb step, all fields required:
                    name, what it holds, when to use it, and documents when kb_doc_detail came with
                    the click. Create makes it in the genie's folder, puts it on the live genie
                    (assign_knowledge_bases) and keeps {id, name, about, use_when} in forge_state.kb.
                    Picked documents are registered and handed to the recipe as Add documents
                    does (call_kb_attach, then kb_attach_result shows the manage card). The
                    genie's instructions get a "Your knowledge base: check it first" section
                    (between <!-- genie-console:knowledge-base --> markers, so a second run replaces
                    it instead of adding another): the genie's own instructions say little about its
                    knowledge base, and without it the genie looks in one only when asked. Input
                    kb_instructions = on | off, blank = on; off leaves the instructions alone.
                    Nothing is written unless the current instructions were read first. The
                    responder also sends the knowledge base with every question (its kb_note
                    input), which covers a genie whose instructions could not be updated. If Workato
                    refuses to attach it, the knowledge base is still kept (so no duplicate is
                    made), the instructions are left alone, and the card says how to attach it.
On Submit the step's message is edited into a one-line "done" and the next
step is posted beneath it. A bad answer re-renders the same step with the
reason, so the loop only moves forward on valid input.

STATE
    The data table row is the only state. While a setup is in progress the row's
    record_key is "draft:<thread_ts>"; every button carries that key in its
    value, so a click finds its row with nothing else to remember. Confirm
    rekeys the row to "<KEYWORD>:<CHANNEL_ID>" -- the key the router recipe
    looks up -- so an unfinished draft can never answer a question.
    Integra's work is kept in rows of their own (record_type forge_part, key
    "forge:<thread_ts>:s0".."s5" for the planned skills and ":notes" for the
    project notes): a full plan and the notes together pass the 10,000 characters
    one text column holds. The setup row's forge_state is only the outline --
    job, next, folder, card, each skill's name and state, and the knowledge
    base's id and name (put there by the kb step, before Integra starts).

DESIGN NOTES
    * env (dev | prod, blank = dev) picks which genie_console table is read and written:
      DEV_TABLE_ID or PROD_TABLE_ID (same columns in both; see resolve_table_id). Blank is the
      table this step has always used, so an existing recipe needs no change -- a production
      recipe must set env = prod explicitly. table_id, if set, overrides env entirely (e.g. for
      a one-off sandbox copy).
    * Column UUIDs appear exactly once, in COLUMNS. None = not in the table yet.
    * Personas are data (PERSONAS); add one by adding an entry.
    * Asset lists are stored as compact JSON [{"id":..,"name":..}] so the master
      genie can be handed exact IDs. A text column holds 10,000 characters, so
      lists are capped at COLUMN_LIMIT and a warning says what was cut.
    * dry_run: reads still happen, but nothing is posted or written; the blocks
      that would have been posted come back in blocks_json.

WHO MAY CREATE A GENIE
    authorized_users   comma-separated email addresses. When set, only those people can start a
                       setup (recipeconfig) or make a new genie from the chooser; anyone else gets
                       a polite message only they can see, and nothing is saved. Matched against
                       the Slack profile email (needs users:read.email), ignoring case. Blank = no
                       limit. If the email can't be read, or the list holds no address, nobody
                       is let through. Managing an existing genie stays with its creator and the
                       owners of its projects.

OPTIONAL INPUTS FOR THE LOOK (add them to the function recipe's input schema; blank = default)
    persona_picker  list | carousel   the persona step: a dropdown (default) or one card per persona
    look            new | single | old   the confirm summary: a table per kind (default), one
                                      combined table, or the old text lists. old also gives the
                                      first version of the "channel already has a genie" screen.
                                      Slack refusing a look falls back to the next plainer one and
                                      says why in warnings. Persona carousel: refused -> dropdown.
    "No skills" is offered on the details step and again when the skills are listed to pick from.
    analyst_skill_always   on | off, blank = on   on: the shared analyst skill is attached to
                                      every genie even when "No skills" was picked (that then
                                      means no project-specific lookup skills, not literally none).
                                      off: the old behaviour (no skill at all for "No skills").
    data_table_skills   on | off, blank = on (the default)   on: a genie built with "No skills"
                                      still gets a read-only lookup skill for every table in
                                      `data_tables` -- Integra's plan job is otherwise skipped
                                      entirely for "No skills" (see start_integra), which left a
                                      genie no way to read its own data tables but to ask the
                                      shared analyst skill, which depends on a tool that is not
                                      always available (see integra.md). off: the old behaviour,
                                      "No skills" skips the plan job completely.

Input and output schemas: genie_console_input_schema.json /
genie_console_output_schema.json
"""

import concurrent.futures
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from copy import deepcopy
from datetime import datetime, timezone

# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------

# Same genie_console table, two copies: every column's field_id is identical between them (checked
# against dev_data_table.json / production_data_table.json), only the table itself differs.
DEV_TABLE_ID = "6d53d2dd-c00d-4130-aa1c-b0cbfdcc484c"        # genie_console, dev
PROD_TABLE_ID = "0f600474-b13e-46d8-b9c2-6429483ea212"       # genie_console, production
DEFAULT_TABLE_ID = DEV_TABLE_ID      # Table() / resolve_columns()'s own default when table_id
                                     # is left out entirely (not through resolve_table_id)
ENV_MODES = ("dev", "prod")
ENV_DEFAULT = "dev"                 # blank env = dev: the table this step has always used

TABLE_QUERY_URL = "https://data-tables.workato.com/api/v1/tables/{}/query"      # + table_id
TABLE_RECORDS_URL = "https://data-tables.workato.com/api/v1/tables/{}/records"  # + table_id
TABLE_RECORD_URL = TABLE_RECORDS_URL + "/{}"                 # + table_id, record_id
TABLE_SCHEMA_URL = "https://www.workato.com/api/data_tables/{}"                 # + table_id


def env_mode(value):
    """"dev" or "prod": the `env` input, blank = ENV_DEFAULT. "production" is accepted as a
    synonym for "prod", since that is how the table is labelled in Workato."""
    value = str(value or "").strip().lower()
    if value == "production":
        value = "prod"
    return value if value in ENV_MODES else ENV_DEFAULT


def resolve_table_id(input):
    """The genie_console table this call reads and writes. An explicit table_id input always
    wins (e.g. to point at a one-off sandbox copy); otherwise env (dev | prod, blank = dev) picks
    DEV_TABLE_ID or PROD_TABLE_ID. Blank env and blank table_id is DEV_TABLE_ID, the table this
    step has always used, so an existing recipe needs no change -- a production recipe must set
    env = prod (or pass PROD_TABLE_ID as table_id) explicitly."""
    explicit = str(input.get("table_id") or "").strip()
    if explicit:
        return explicit
    return PROD_TABLE_ID if env_mode(input.get("env")) == "prod" else DEV_TABLE_ID

WORKATO_API = "https://www.workato.com/api"
PROJECTS_URL = WORKATO_API + "/projects?page={}&per_page=100"
FOLDER_ASSETS_URL = WORKATO_API + "/export_manifests/folder_assets?folder_id={}"
RECIPE_START_URL = WORKATO_API + "/recipes/{}/start"   # AIRO MCP has no start tool
RECIPE_STOP_URL = WORKATO_API + "/recipes/{}/stop"     # ...nor a stop tool
GENIE_API_URL = WORKATO_API + "/agentic/genies/{}"     # GET one genie (its "state")
GENIE_START_URL = GENIE_API_URL + "/start"             # POST, no body. A new genie is created
                                                       # stopped; genie_update can't start it
GENIE_REMOVE_SKILLS_URL = GENIE_API_URL + "/remove_skills"   # POST {"skill_ids": [..]}; answers
                                                       # with the skills still on the genie
KB_URL = WORKATO_API + "/agentic/knowledge_bases"      # POST creates one; AIRO has no such tool
KB_ASSIGN_URL = GENIE_API_URL + "/assign_knowledge_bases"   # POST {"knowledge_base_ids": [id]};
                                                       # genie_create has no field for one
# The two create-knowledge-base fields the docs mark required but give no values for. "recipe"
# is the docs' own example; data_sources is left out of the request while this is empty.
KB_SOURCE_TYPE = "recipe"
KB_DATA_SOURCES = ""
FOLDER_RECIPES_URL = WORKATO_API + "/recipes?folder_id={}&page={}&per_page=100"
CONNECTIONS_URL = WORKATO_API + "/connections?page={}&per_page=100"
FOLDERS_URL = WORKATO_API + "/folders"                 # ...nor a create-folder tool
RECIPE_URL = WORKATO_API + "/recipes/{}?exclude_code=yes"   # + &version_no=N for an older version
GENIE_FOLDER_NAME = "Genie - {}"                       # where Integra puts a genie + its skills
# What forge_folder_id means. inside (blank = inside): it is the PARENT, and each genie gets its own
# "Genie - <name>" folder in it (made once, reused on a retry), with the genie, its skills and its
# knowledge base in that. shared: the old behaviour, forge_folder_id is the one folder every genie is
# built in, nothing is created and its running recipes are not stopped.
FOLDER_MODES = ("inside", "shared")
FOLDER_MODE_DEFAULT = "inside"


def folder_mode(value):
    value = str(value or "").strip().lower()
    return value if value in FOLDER_MODES else FOLDER_MODE_DEFAULT
# The shared skill every genie gets: hands recipe / job / table questions to the
# master genie (which has AIRO MCP). Its handle comes in as analyst_skill_handle.
ANALYST_SKILL_NAME = "Workato · Ask integration analyst"
GENIE_URL = "https://app.workato.com/genies/{}/overview"
KB_PAGE_URL = "https://app.workato.com/knowledge/{}"
PROJECT_URL = "https://app.workato.com/recipes?fid={}#assets"

SLACK_API = "https://slack.com/api/"
# Added to every message the step posts or edits: links in them (the genie, its knowledge base,
# the projects) are for clicking, and Slack would otherwise unfold each into a big preview card.
NO_UNFURL = {"unfurl_links": False, "unfurl_media": False}

HTTP_TIMEOUT = 30
PROJECT_PAGES = 10
COLUMN_LIMIT = 9500              # 500 under the 10,000-character column limit
PART_TYPE = "forge_part"         # record_type of the rows holding Integra's plan, results, notes
SPEC_TEXT_MAX = 1500             # longest string kept in a planned skill's spec or result
SPEC_ITEMS_MAX = 40              # most entries kept of any list in them
NOTES_MAX = 8000                 # characters of project notes kept
SLACK_OPTIONS_MAX = 100          # a Slack select holds at most 100 options
SLACK_OPTION_TEXT = 75           # ...each with at most 75 characters of text
PLACEHOLDER_MAX = 150            # Slack's limit for a placeholder
SUMMARY_LIST_MAX = 10            # assets listed per type on the confirm step (text lists, one table)
SUMMARY_TABLE_ROWS = 100         # rows in one confirm table, header included; the rest is "… and N more"
SUMMARY_NAME_MAX = 55            # characters of each asset name shown there
SUMMARY_COLOR = "#2eb886"        # the confirm summary's attachment bar
OWNER_EMAIL_DOMAIN = "coursera.org"   # a project's owner: first recipe version written by this domain
OWNER_MAX_VERSIONS = 30          # one request per version walked, so this bounds the work

RECORD_TYPE = "channel_genie"
GENIE_CHANNEL_TYPE = "genie_channel"
DRAFT_PREFIX = "draft:"
CANCELLED_PREFIX = "cancelled:"

# --------------------------------------------------------------------------
# Column map -- the only place a field UUID appears
# --------------------------------------------------------------------------

COLUMNS = {
    "record_type":     "f7253c35-2566-411e-9e60-c273e271d0db",
    "record_key":      "a68f2119-5168-4cca-b28c-f25b8d998ea3",
    "id":              "434caf4f-8243-42e3-8ec8-d0732829458e",   # master genie handle
    "channel":         "910af0ed-f992-4707-a509-be760593b203",   # channel ID
    "workato_projects": "bb65e886-001e-4c76-98e1-e39c30b0b7b5",  # JSON
    "recipes":         "68ffbdfa-b286-4821-81b2-e1115603d599",   # JSON
    "lookup_tables":   "517959b3-745c-4742-bf2a-a63002d85694",   # JSON
    "data_tables":     "15f782e5-ebcd-4ae4-a2f6-3126cf94d424",   # JSON
    "creator_name":    "bfe00319-33f9-457a-8e9c-2d4d743a3a5f",
    "creator_id":      "7791d979-e9ea-407b-9e19-dab7facce631",
    "creator_email":   "94fa5f94-ce4e-4d6e-944f-d4ec9a4621ee",
    "invoke_keyword":  "e11379fd-9f0e-4462-b591-628601c7acc3",
    "persona":         "6e2cf0fc-bbaf-47f4-8f69-4521d6a4e1f9",
    "created_at":      "1be76181-05f8-4134-b410-455fceebbb7f",
    "genie_name":      "c294a065-0718-4211-8b95-a07f8923881e",
    "status":          "6b76da26-90e4-42ef-a556-e376ed6fbd8f",   # see STATUS_*
    "setup_thread_ts": "00f5e6dc-d335-48b0-96bf-d19312aadad8",   # kept after rekeying
    "updated_at":      "8f9aa1b3-3674-40f6-81f9-b189fc04ebd7",   # stamped on every save
    "other_assets":    "906794d0-62ab-4830-a86b-b1f14e0ce84e",   # JSON: connections, ...
    # The persona's prompt, copied in at Confirm so the responder reads it with
    # the row. Edit the cell to tune one genie.
    "system_prompt":   "c9e4fc54-83f8-4cf6-917b-dd52dadb1878",
    "genie_purpose":   "911f1a86-857b-4675-a7dd-47d476b0b083",   # what this genie should do
    "skills":          "73e51201-9e67-41f5-aa89-0afc4b57d0db",   # JSON: skills Integra built
    # JSON: where the Integra loop is (job, plan, which skills built / failed, folder).
    # A None column ID is looked up by name at run time (resolve_columns).
    "forge_state":     "612b517c-6267-470f-a0d0-35d132c4172e",
    "project_owner":   "527df99b-1f3b-46b0-9d3c-1a3b9a4e9173",   # JSON: [{project, name, mention}]
}

# --------------------------------------------------------------------------
# Status -- written on every submit. The router answers only for STATUS_ACTIVE.
# --------------------------------------------------------------------------

STATUS_STARTED = "started"                 # recipeconfig typed, persona not chosen
STATUS_PERSONA = "persona_selected"        # persona saved, projects not chosen
STATUS_PROJECTS = "projects_selected"      # projects and their assets saved
STATUS_DETAILS = "details_entered"         # name, keyword, channel saved
STATUS_KB = "kb_selected"                  # knowledge base made or skipped; Integra not started
STATUS_KB_ATTACHING = "kb_attaching"       # knowledge base made; its documents being attached
STATUS_BUILDING = "building"               # Integra is creating the genie and its skills
STATUS_BUILT = "built"                     # Integra finished; waiting for Confirm
STATUS_BUILD_FAILED = "build_failed"       # Integra failed; Try again is offered
STATUS_ACTIVE = "active"                   # confirmed: live in its channel
STATUS_CANCELLED = "cancelled"
STATUS_PAUSED = "paused"                   # a live genie switched off by its creator: it stays on the
                                           # manage card (Resume) but the responder never answers for it

# --------------------------------------------------------------------------
# Personas
# --------------------------------------------------------------------------
# `instructions` is what the router hands the master genie with every question,
# so it is written for the genie, not for the person picking.

PERSONAS = [
    {"key": "support", "label": "Support",
     "about": "Troubleshoot failed jobs, missing or mismatched records",
     "instructions": "You are a support engineer for these integrations. Find why "
                     "a record did or did not sync: check recent jobs, read the "
                     "recipe conditions, compare source and target. Give the "
                     "likely cause and the fix."},
    {"key": "analyst", "label": "Analyst",
     "about": "Sync volumes, job trends, data in tables and lookups",
     "instructions": "You are a data analyst for these integrations. Answer with "
                     "numbers: job counts, success rates, volumes, what is in the "
                     "data and lookup tables. State the time range you used."},
    {"key": "business", "label": "Business guide",
     "about": "Explain what the integration does in business terms",
     "instructions": "You talk to business users about these integrations. Avoid "
                     "recipe jargon: say what happens to a quote, order or "
                     "account, when, and what the user should do next. Never say "
                     "that you are keeping it simple or plain; just talk that way."},
    {"key": "developer", "label": "Developer",
     "about": "Recipe logic, field mappings, change impact",
     "instructions": "You are a Workato developer on this project. Explain recipe "
                     "logic step by step, field mappings and conditions, and what "
                     "a proposed change would affect. Cite recipe names and IDs."},
    {"key": "auditor", "label": "Auditor",
     "about": "Who changed what, versions, connections and access",
     "instructions": "You review these integrations for control and change. Report "
                     "versions, last changes, connections used and who has access. "
                     "Flag anything that looks unreviewed or risky."},
]
PERSONA_BY_KEY = {p["key"]: p for p in PERSONAS}

# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------

STEPS = ("persona", "projects", "details", "kb", "build", "confirm")

# Every button's action_id contains "gc_console": the click recipe's trigger filters
# on that one word, so a new button only has to carry it. The selects and text inputs
# (gc_persona_select, gc_name_input, ...) must NOT: they fire as the person picks
# values, and the filter then keeps those from starting a job at all.
ACTION_PERSONA = "gc_console_persona_submit"
ACTION_PERSONA_PICK = "gc_console_persona_pick"   # a persona card's button (persona_picker = carousel)
ACTION_PROJECTS = "gc_console_projects_submit"
ACTION_PROJECTS_NEXT = "gc_console_projects_next"
ACTION_PROJECTS_PREV = "gc_console_projects_prev"
ACTION_DETAILS = "gc_console_details_submit"
ACTION_KB_CREATE = "gc_console_kb_create"
ACTION_KB_SKIP = "gc_console_kb_skip"
ACTION_INTEGRA_RETRY = "gc_console_forge_retry"
ACTION_CONFIRM = "gc_console_confirm"
ACTION_CANCEL = "gc_console_cancel"
# Manage a genie that exists (GENIECONFIG typed in a channel that already has one). Their
# value is the genie's row key (KEYWORD:CHANNEL), not a draft key.
ACTION_NEW = "gc_console_new"                   # "Create a new genie" on the chooser
ACTION_MANAGE = "gc_console_manage"             # open the manage card
ACTION_RESYNC = "gc_console_resync"             # re-send the knowledge base's documents
ACTION_DESC = "gc_console_desc"                 # open the edit-description form
ACTION_DESC_SAVE = "gc_console_desc_save"       # check the new text, ask to confirm
ACTION_DESC_APPLY = "gc_console_desc_apply"     # confirmed: write it
ACTION_MANAGE_DONE = "gc_console_manage_done"   # back to the manage card
ACTION_INSTR = "gc_console_instr"               # open the instructions editor (the sections to pick from)
ACTION_INSTR_EDIT = "gc_console_instr_edit"     # the picked section, in a form
ACTION_INSTR_SAVE = "gc_console_instr_save"     # check the new text, ask to confirm
ACTION_INSTR_APPLY = "gc_console_instr_apply"   # confirmed: write it to the genie in Workato
ACTION_INSTR_RESTORE = "gc_console_instr_restore"   # put the section back as it was before the last change
ACTION_INSTR_FILE = "gc_console_instr_file"     # the full instructions as a file in the thread
ACTION_INSTR_ADD = "gc_console_instr_add"       # a form for something that fits no part: where it goes is worked out
ACTION_INSTR_ADD_SAVE = "gc_console_instr_add_save"   # the typed text: suggest a part or a new section
ACTION_INSTR_PLACE = "gc_console_instr_place"   # the chosen place (or new section name): show the change to confirm
ACTION_INSTR_SYNC = "gc_console_instr_sync"     # build the skills (and knowledge-base) sections from what is attached
ACTION_CHANNELS = "gc_console_channels"
ACTION_CHANNELS_SAVE = "gc_console_channels_save"
ACTION_PROJECTS_ADD = "gc_console_projects_add"
ACTION_PROJECTS_ADD_APPLY = "gc_console_projects_add_apply"
ACTION_PROJECTS_REMOVE = "gc_console_projects_remove"
ACTION_PROJECTS_REMOVE_APPLY = "gc_console_projects_remove_apply"
ACTION_DOCS = "gc_console_docs"                 # open the add-documents picker (the Click recipe
                                                # fetches the Drive file list for this click too)
ACTION_DOCS_SAVE = "gc_console_docs_save"       # register the picked documents and sync
ACTION_KB_ADD = "gc_console_kb_add"             # open the add-knowledge-base form (a genie with none; the
                                                # Click recipe fetches the Drive file list for this click too)
ACTION_KB_ADD_SAVE = "gc_console_kb_add_save"   # make the knowledge base, put it on the genie, sync documents
ACTION_SKILLS_ADD = "gc_console_skills_add"     # plan new skills for a live genie (Integra reads the project)
ACTION_SKILLS_REMOVE = "gc_console_skills_remove"   # open the remove-skills picker
ACTION_SKILLS_REMOVE_APPLY = "gc_console_skills_remove_apply"   # detach the picked skills
# Not a manage action: its value is a draft key (the setup's, or the clone row an "add skills" run
# works in), because it carries on a Integra loop. Picks which of the planned skills to build.
ACTION_SKILLS_PICK = "gc_console_skills_pick"
ACTION_SKILLS_NONE = "gc_console_skills_none"     # "No skills": build the genie with none
ACTION_PAUSE = "gc_console_pause"               # stop the genie answering (reversible); creator only
ACTION_RESUME = "gc_console_resume"             # let a paused genie answer again; creator only
ACTION_DELETE = "gc_console_delete"             # ask "delete this genie?"; creator only
ACTION_DELETE_APPLY = "gc_console_delete_apply" # confirmed: delete it; creator only
# Not a manage action: its value is a draft key. Sent by the "Which connections?" card (see
# resolve_connections), which is only posted when a project's recipes use more than one connection for
# the same app.
ACTION_CONNECTIONS_PICK = "gc_console_connections_pick"
MANAGE_ACTIONS = (ACTION_PAUSE, ACTION_RESUME, ACTION_DELETE, ACTION_DELETE_APPLY, ACTION_MANAGE, ACTION_RESYNC, ACTION_DESC, ACTION_DESC_SAVE,
                  ACTION_DESC_APPLY, ACTION_MANAGE_DONE, ACTION_DOCS, ACTION_DOCS_SAVE,
                  ACTION_SKILLS_ADD, ACTION_SKILLS_REMOVE, ACTION_SKILLS_REMOVE_APPLY,
                  ACTION_KB_ADD, ACTION_KB_ADD_SAVE, ACTION_CHANNELS, ACTION_CHANNELS_SAVE,
                  ACTION_PROJECTS_ADD, ACTION_PROJECTS_ADD_APPLY,
                  ACTION_PROJECTS_REMOVE, ACTION_PROJECTS_REMOVE_APPLY,
                  ACTION_INSTR, ACTION_INSTR_EDIT, ACTION_INSTR_SAVE, ACTION_INSTR_APPLY, ACTION_INSTR_RESTORE,
                  ACTION_INSTR_FILE, ACTION_INSTR_ADD, ACTION_INSTR_ADD_SAVE, ACTION_INSTR_PLACE, ACTION_INSTR_SYNC)
# The `manage_kb` input (on | off, blank = MANAGE_KB_DEFAULT) turns the manage card's "Add knowledge
# base" button on or off. Off is the card as it was: no button, and a click on an old one is refused.
# main() sets MANAGE_KB_ADD from it at the start of every call.
MANAGE_KB_MODES = ("on", "off")
MANAGE_KB_DEFAULT = "on"
MANAGE_KB_ADD = MANAGE_KB_DEFAULT == "on"
# The `lifecycle` input (on | off, blank = LIFECYCLE_DEFAULT): on puts Pause (or Resume) and Delete on
# the manage card for the person who CREATED the genie, and only for them (a project owner can still
# manage skills, documents and the description, but not pause or delete). Off is the card as it was.
# main() sets MANAGE_LIFECYCLE from it, and MANAGE_VIEWER to the person who clicked, at the start of
# every call, so the card is built for whoever is looking at it.
LIFECYCLE_MODES = ("on", "off")
LIFECYCLE_DEFAULT = "on"
MANAGE_LIFECYCLE = LIFECYCLE_DEFAULT == "on"
# The `analyst_skill_always` input (on | off, blank = ANALYST_SKILL_ALWAYS_DEFAULT): on attaches the
# shared analyst skill to every genie Integra builds even when the person picked "No skills" on the
# details step -- "No skills" then means no project-specific lookup skills, not literally none. Off
# is the old behaviour ("No skills" means none, the shared skill included). Blank is on: a genie with
# no skill at all can't read a recipe or a job, so passing analyst_skill_handle is enough.
ANALYST_SKILL_ALWAYS_MODES = ("on", "off")
ANALYST_SKILL_ALWAYS_DEFAULT = "on"
# The `data_table_skills` input (on | off, blank = DATA_TABLE_SKILLS_DEFAULT): "No skills" on the
# details step skips Integra's plan job entirely (see start_integra), so a genie built that way has
# no skill of its own for any of the project's data tables -- it can only ask the shared analyst
# skill, which depends on a tool that is not always available (see integra.md). on (the default)
# still runs a plan job in that case, scoped to data tables only (plan_scope: data_tables_only,
# no recipes read, no project-specific skills), and builds every skill it plans with no picker, the
# same way the analyst skill is attached automatically. off is the old behaviour: "No skills" means
# no plan job at all, data tables included.
DATA_TABLE_SKILLS_MODES = ("on", "off")
DATA_TABLE_SKILLS_DEFAULT = "on"
MANAGE_VIEWER = ""
# Not buttons: the daily sync recipe asks for the genies to visit, then once per genie.
ACTION_KB_SYNC_LIST = "kb_sync_list"    # -> sync_keys: [{record_key}], the genies that have a knowledge base
ACTION_KB_RESYNC = "kb_resync"          # action_value = a genie's row key
KEY_FREE_ACTIONS = MANAGE_ACTIONS + (ACTION_KB_SYNC_LIST, ACTION_KB_RESYNC)
KB_DOC_TYPE = "kb_doc"                  # one row per document in a genie's knowledge base
AUDIT_TYPE = "audit_log"                # one row per change made from the manage card
# Not buttons: the function recipe's REPEAT loop calls these, once per Integra job
# and once after it attached the knowledge base's documents.
ACTION_INTEGRA_NEXT = "forge_next"        # top of the loop: the task for Integra's next job
ACTION_INTEGRA_RESULT = "forge_result"    # after Integra answers: record it, show progress
ACTION_KB_ATTACH_RESULT = "kb_attach_result"   # after the recipe attached the documents

PURPOSE_MIN, PURPOSE_MAX = 30, 2900   # the "what should it do" text, in characters
KB_DESCRIPTION_MIN, KB_DESCRIPTION_MAX = 20, 500   # the knowledge base's description, likewise
KB_WHEN_MIN, KB_WHEN_MAX = 10, 300   # "when should the genie use it", likewise
KB_DOCS_MAX = SLACK_OPTIONS_MAX   # documents offered: as many as one Slack select holds
KB_ATTACH_OK = ("success", "succeeded", "ok", "true")   # kb_attach_status values meaning it worked

# Integra works in small jobs, one Assign-task call each, because a genie task
# stops after a fixed number of steps: plan -> build_skill (once per skill) ->
# create_genie. The function recipe loops while call_forge is true.
JOB_PLAN, JOB_SKILL, JOB_GENIE, JOB_DONE = "plan", "build_skill", "create_genie", "done"
MAX_SKILLS = 20      # most skills one plan may hold (Integra is told this as max_skills)
INTEGRA_MAX_RETRIES = 10  # retries after the initial attempt, per Integra job
SKILLS_ALL, SKILLS_PICK, SKILLS_NONE = "all", "pick", "none"   # details step: every planned skill / let me choose / none
STATUS_ADD_DONE = "add_done"     # an "add skills" run that finished (its clone row; not a live genie)
# A second run of the same Submit (a recipe retry) is ignored while the build
# is this fresh; after that the setup is treated as stuck and may start again.
BUILDING_FRESH_MINUTES = 30

# Shown in place of the buttons the moment a click is handled, before any slow
# call, so the person sees the click land. :loading-2: is this workspace's
# spinner emoji (the SNAP bot uses it too).
LOADING_TEXT = {
    ACTION_PERSONA: "Saving persona and loading projects…",
    ACTION_PERSONA_PICK: "Saving persona and loading projects…",
    ACTION_PROJECTS: "Loading recipes, lookup tables and data tables…",
    ACTION_PROJECTS_NEXT: "Loading more projects…",
    ACTION_PROJECTS_PREV: "Loading previous projects…",
    ACTION_DETAILS: "Checking name and keyword…",
    ACTION_KB_CREATE: "Creating the knowledge base…",
    ACTION_KB_SKIP: "Skipping the knowledge base…",
    ACTION_CONFIRM: "Switching it on…",
    ACTION_CANCEL: "Cancelling…",
    ACTION_NEW: "Starting a new genie…",
    ACTION_MANAGE: "Opening…",
    ACTION_RESYNC: "Syncing the knowledge base…",
    ACTION_DESC: "Opening…",
    ACTION_DESC_SAVE: "Checking the new description…",
    ACTION_DESC_APPLY: "Saving the new description…",
    ACTION_MANAGE_DONE: "Opening…",
    ACTION_INSTR: "Reading the genie's instructions…",
    ACTION_INSTR_EDIT: "Opening the section…",
    ACTION_INSTR_SAVE: "Checking the new text…",
    ACTION_INSTR_APPLY: "Saving the instructions in Workato…",
    ACTION_INSTR_RESTORE: "Putting the section back…",
    ACTION_INSTR_FILE: "Attaching the instructions…",
    ACTION_INSTR_ADD: "Opening…",
    ACTION_INSTR_ADD_SAVE: "Working out where it belongs…",
    ACTION_INSTR_PLACE: "Preparing the change…",
    ACTION_INSTR_SYNC: "Reading the attached skills…",
    ACTION_PROJECTS_ADD: "Loading projects…",
    ACTION_PROJECTS_ADD_APPLY: "Refreshing project assets and owners…",
    ACTION_PROJECTS_REMOVE_APPLY: "Refreshing the remaining projects…",
    ACTION_DOCS: "Loading the documents…",
    ACTION_DOCS_SAVE: "Adding the documents…",
    ACTION_KB_ADD: "Opening…",
    ACTION_KB_ADD_SAVE: "Creating the knowledge base…",
    ACTION_CONNECTIONS_PICK: "Saving the connections…",
    ACTION_PAUSE: "Pausing the genie…",
    ACTION_RESUME: "Resuming the genie…",
    ACTION_DELETE: "Opening…",
    ACTION_DELETE_APPLY: "Deleting the genie…",
    ACTION_SKILLS_ADD: "Asking Integra to look for skills to add…",
    ACTION_SKILLS_REMOVE: "Opening…",
    ACTION_SKILLS_REMOVE_APPLY: "Removing the skills…",
    ACTION_SKILLS_PICK: "Building the skills you picked…",
    ACTION_SKILLS_NONE: "Creating the genie without skills…",
}
LOADING_EMOJI = ":loading-2:"

RESERVED_KEYWORDS = {
    "THE", "AND", "FOR", "HELP", "HI", "HELLO", "OK", "YES", "NO", "STOP",
    "BOT", "NS", "IT", "ALL", "HERE", "CHANNEL", "THANKS", "PLEASE",
    "RECIPECONFIG",
}

# Folder-asset types and the column each one is stored in.
ASSET_COLUMNS = {
    "recipe": "recipes",
    "lookup_table": "lookup_tables",
    "data_table": "data_tables",
    "workato_db_table": "data_tables",
}


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def _request(url, headers, payload=None, method="GET"):
    """Returns (body, error). Never raises."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            raw = response.read().decode("utf-8")
            return (json.loads(raw) if raw else {}), None
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        return None, "HTTP {} {} {}: {}".format(error.code, method,
                                                url.split("/")[2], detail)
    except Exception as error:                                    # noqa: BLE001
        return None, "{}: {}".format(type(error).__name__, str(error)[:200])


def _workato_headers(token):
    return {"Authorization": "Bearer {}".format(token),
            "Content-Type": "application/json"}


def to_column(value):
    """A list or dict as stored in a text column. Characters are counted as
    stored, so this keeps non-ASCII ones (· — …) as one character, not \\uXXXX."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


# --------------------------------------------------------------------------
# Data table
# --------------------------------------------------------------------------

def resolve_columns(token, warnings, table_id=DEFAULT_TABLE_ID):
    """Fill in any COLUMNS entry left as None from the table's live schema, by
    column name -- so a column added to the table works without a code change."""
    missing = [name for name, uuid in COLUMNS.items() if not uuid]
    if not missing or not token:
        return
    body, error = _request(TABLE_SCHEMA_URL.format(table_id), _workato_headers(token))
    if error:
        warnings.append("table schema: " + error)
        return
    data = (body or {}).get("data") or body or {}
    by_name = {f.get("name"): f.get("field_id") for f in data.get("schema") or []}
    for name in missing:
        if by_name.get(name):
            COLUMNS[name] = by_name[name]


class Table(object):
    """genie_console data table access, by column name rather than UUID."""

    def __init__(self, token, dry_run=False, table_id=None):
        self.headers = _workato_headers(token)
        self.dry_run = dry_run
        self.errors = []
        self.written = []
        table_id = table_id or DEFAULT_TABLE_ID
        self.query_url = TABLE_QUERY_URL.format(table_id)
        self.records_url = TABLE_RECORDS_URL.format(table_id)
        self.record_url = TABLE_RECORD_URL.format(table_id, "{}")   # one "{}" left, for record_id

    def find(self, record_key):
        """(row, error). row is None when there is no such record."""
        body, error = _request(self.query_url, self.headers,
                               {"where": {"record_key": {"$eq": record_key}},
                                "limit": 1}, "POST")
        if error:
            return None, "table.query " + error
        columns = [f.get("name") for group in body.get("schema", []) for f in group]
        for row in body.get("data", []):
            return dict(zip(columns, [v for group in row for v in group])), None
        return None, None

    def search(self, where, limit=100):
        """(rows, error): every row matching `where`, keyed by column name."""
        body, error = _request(self.query_url, self.headers,
                               {"where": where, "limit": limit}, "POST")
        if error:
            return [], "table.query " + error
        columns = [f.get("name") for group in body.get("schema", []) for f in group]
        return [dict(zip(columns, [v for group in row for v in group]))
                for row in body.get("data", [])], None

    def _document(self, fields):
        document = {}
        for name, value in fields.items():
            uuid = COLUMNS.get(name)
            if not uuid:
                continue                    # not a column in the table; see COLUMNS
            if isinstance(value, (list, dict)):
                value = to_column(value)
            document["$" + uuid] = value
        return document

    def save(self, row, fields):
        """Create when row is None, otherwise update it in place."""
        self.written.append({"action": "update" if row else "create",
                             "fields": sorted(fields)})
        if self.dry_run:
            return True
        if row:
            record_id = row.get("$record_id")
            if not record_id:
                self.errors.append("row has no $record_id")
                return False
            _body, error = _request(self.record_url.format(record_id), self.headers,
                                    {"document": self._document(fields)}, "PUT")
        else:
            _body, error = _request(self.records_url, self.headers,
                                    {"document": self._document(fields)}, "POST")
        if error:
            self.errors.append("table.save " + error)
            return False
        return True

    def delete(self, row):
        """Delete one row from the table (a hard delete). True when it is gone."""
        self.written.append({"action": "delete", "fields": []})
        if self.dry_run:
            return True
        record_id = (row or {}).get("$record_id")
        if not record_id:
            self.errors.append("row has no $record_id")
            return False
        _body, error = _request(self.record_url.format(record_id), self.headers, None, "DELETE")
        if error:
            self.errors.append("table.delete " + error)
            return False
        return True


# --------------------------------------------------------------------------
# Workato API
# --------------------------------------------------------------------------

def _items(body, *keys):
    """The list in a response, whether it is the body or under a key."""
    if isinstance(body, list):
        return body
    for key in keys:
        value = (body or {}).get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            inner = _items(value, *keys)
            if inner:
                return inner
    return []


def list_projects(token):
    """(projects, error). Each project: {id, name, folder_id}, sorted by name."""
    projects = []
    for page in range(1, PROJECT_PAGES + 1):
        body, error = _request(PROJECTS_URL.format(page), _workato_headers(token))
        if error:
            return [], "projects " + error
        batch = _items(body, "items", "result", "data")
        projects.extend({"id": p.get("id"), "name": p.get("name") or "",
                         "folder_id": p.get("folder_id")}
                        for p in batch if p.get("folder_id"))
        if len(batch) < 100:
            break
    projects.sort(key=lambda p: p["name"].lower())
    return projects, None


def folder_assets(token, folder_id):
    """(assets, error). Each asset as the export manifest API returns it."""
    body, error = _request(FOLDER_ASSETS_URL.format(folder_id), _workato_headers(token))
    if error:
        return [], "folder_assets {} {}".format(folder_id, error)
    return _items(body, "result", "assets", "items"), None


def ensure_folder(token, parent_id, name):
    """(folder_id, error). The subfolder `name` under parent_id, created if it is
    not there yet -- so a retry reuses the folder the first attempt made."""
    headers = _workato_headers(token)
    for page in range(1, PROJECT_PAGES + 1):
        body, error = _request("{}?parent_id={}&page={}&per_page=100".format(
            FOLDERS_URL, parent_id, page), headers)
        if error:
            return None, "folders " + error
        batch = _items(body, "items", "result", "data")
        for folder in batch:
            if (folder.get("name") or "").strip().lower() == name.lower():
                return folder.get("id"), None
        if len(batch) < 100:
            break
    body, error = _request(FOLDERS_URL, headers, {"name": name, "parent_id": parent_id}, "POST")
    if error:
        return None, "create folder " + error
    folder_id = (body or {}).get("id") or ((body or {}).get("result") or {}).get("id")
    return (folder_id, None) if folder_id else (None, "create folder: no id in the response")


def recipe_version(token, recipe_id, version_no=None):
    """(recipe, error). version_no None is the newest version."""
    url = RECIPE_URL.format(recipe_id)
    if version_no:
        url += "&version_no={}".format(version_no)
    body, error = _request(url, _workato_headers(token))
    return (body if isinstance(body, dict) else None), error


def find_owner(token, recipe_id):
    """(owner, error). Workato has no project-owner field, so the owner is the author
    of the recipe's first version written by an OWNER_EMAIL_DOMAIN address; versions
    by contractors or service accounts are skipped. owner is {name, email}, or None
    when no version in the first OWNER_MAX_VERSIONS has such an author."""
    latest, error = recipe_version(token, recipe_id)
    if error:
        return None, "recipe {} {}".format(recipe_id, error)
    newest = int((latest or {}).get("version_no") or 1)
    for version_no in range(1, min(newest, OWNER_MAX_VERSIONS) + 1):
        if version_no == newest:
            recipe = latest
        else:
            recipe, error = recipe_version(token, recipe_id, version_no)
            if error and error.startswith("HTTP 404"):
                continue                      # a gap in the history: keep going
            if error:
                return None, "recipe {} version {} {}".format(recipe_id, version_no, error)
        email = str((recipe or {}).get("version_author_email") or "").strip().lower()
        if email.endswith("@" + OWNER_EMAIL_DOMAIN):
            return {"name": (recipe.get("version_author_name") or "").strip(),
                    "email": email}, None
    return None, None


def group_assets(assets):
    """{'recipes': [...], 'lookup_tables': [...], 'data_tables': [...],
        'other_assets': [...], 'types': {type: count}}"""
    grouped = {"recipes": [], "lookup_tables": [], "data_tables": [],
               "other_assets": [], "types": {}}
    seen = set()
    for asset in assets:
        kind = str(asset.get("type") or "").lower()
        key = (kind, asset.get("id"))
        if key in seen:
            continue
        seen.add(key)
        grouped["types"][kind] = grouped["types"].get(kind, 0) + 1
        entry = {"id": asset.get("id"), "name": asset.get("name") or ""}
        column = ASSET_COLUMNS.get(kind)
        if column:
            grouped[column].append(entry)
        else:
            entry["type"] = kind
            grouped["other_assets"].append(entry)
    return grouped


def fit_column(items, column, warnings):
    """Drop entries from the end until the JSON fits in one text column."""
    kept = list(items)
    while kept and len(to_column(kept)) > COLUMN_LIMIT:
        kept.pop()
    if len(kept) < len(items):
        warnings.append("{}: kept {} of {}; the rest did not fit in the column"
                        .format(column, len(kept), len(items)))
    return kept


# --------------------------------------------------------------------------
# Slack
# --------------------------------------------------------------------------

class Slack(object):
    def __init__(self, token, dry_run=False):
        self.headers = {"Authorization": "Bearer {}".format(token),
                        "Content-Type": "application/json; charset=utf-8"}
        self.dry_run = dry_run
        self.errors = []
        self.last_blocks = []

    def call(self, method, payload):
        body, error = _request(SLACK_API + method, self.headers, payload, "POST")
        if error:
            self.errors.append("slack.{} {}".format(method, error))
            return None
        if not body.get("ok"):
            # Slack says which block is wrong in response_metadata.messages: keep it
            detail = "; ".join(str(m) for m in (body.get("response_metadata") or {}).get("messages") or [])
            self.errors.append("slack.{}: {}{}".format(
                method, body.get("error"), " ({})".format(detail[:300]) if detail else ""))
            return None
        return body

    def post(self, channel, thread_ts, text, blocks, attachments=None):
        self.last_blocks = blocks
        if self.dry_run:
            return "dry-run"
        payload = {"channel": channel, "text": text, "blocks": expanded(blocks), **NO_UNFURL}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        if attachments is not None:
            payload["attachments"] = attachments
        body = self.call("chat.postMessage", payload)
        return (body or {}).get("ts") or ""

    def upload_file(self, channel, thread_ts, filename, content, title, comment=""):
        """Put a file in the thread (Slack's external upload: get a URL, send the bytes, complete it). "" when it is
        there, otherwise why not (missing_scope = the app needs files:write)."""
        if self.dry_run:
            return ""
        data = content.encode("utf-8") if isinstance(content, str) else content
        got, error = _request(SLACK_API + "files.getUploadURLExternal?" + urllib.parse.urlencode(
            {"filename": filename, "length": len(data)}), {"Authorization": self.headers["Authorization"]})
        if error:
            return error
        if not got.get("ok"):
            return str(got.get("error") or "no upload URL")
        try:
            request = urllib.request.Request(got["upload_url"], data=data, method="POST",
                                             headers={"Content-Type": "application/octet-stream"})
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
                response.read()
        except Exception as exc:                                              # noqa: BLE001
            return "upload: {}: {}".format(type(exc).__name__, str(exc)[:150])
        payload = {"files": [{"id": got["file_id"], "title": title}], "channel_id": channel, "initial_comment": comment}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        done = self.call("files.completeUploadExternal", payload)
        return "" if done else (self.errors[-1] if self.errors else "upload not completed")

    def dm(self, user_id, text):
        """A direct message from the app (the user's ID as the channel). True when sent."""
        return bool(self.post(user_id, "", text, done_blocks(text)))

    def update(self, channel, ts, text, blocks, attachments=None):
        """attachments=None leaves the message's attachments alone; [] removes them."""
        self.last_blocks = blocks
        if self.dry_run or not ts:
            return bool(ts)
        payload = {"channel": channel, "ts": ts, "text": text, "blocks": expanded(blocks), **NO_UNFURL}
        if attachments is not None:
            payload["attachments"] = attachments
        return bool(self.call("chat.update", payload))

    def _try(self, method, payload):
        """(body, error code), quietly: the caller decides whether a failure matters."""
        body, error = _request(SLACK_API + method, self.headers, payload, "POST")
        if error:
            return None, error
        if not body.get("ok"):
            return None, body.get("error") or "unknown_error"
        return body, ""

    def join(self, channel):
        """Make sure the app is in `channel`: it only receives a channel's messages
        while it is a member. "" when it is (already, or now); otherwise why not.
        An app joins a public channel itself (scope channels:join); a private one
        needs someone to invite it."""
        if self.dry_run:
            return ""
        info, info_code = self._try("conversations.info", {"channel": channel})
        if not info:
            if info_code == "channel_not_found":
                return "the Slack app cannot see this channel"
            # Without scope or a working API response, membership is unknown.
            self.errors.append("slack.conversations.info for {}: {} (membership not checked)".format(channel, info_code))
            return ""
        found = info.get("channel") or {}
        if found.get("is_archived"):
            return "the channel is archived"
        if found.get("is_member") or found.get("is_private"):
            return ""                   # Slack only shows a private channel to its members
        joined, code = self._try("conversations.join", {"channel": channel})
        if joined:
            return ""
        return {"missing_scope": "the Slack app has no channels:join scope, so it can't "
                                 "join channels itself",
                "method_not_supported_for_channel_type": "a private channel can't be joined "
                                                         "by an app, only invited",
                "channel_not_found": "a private channel can't be joined by an app, only invited",
                "is_archived": "the channel is archived"}.get(code, code)

    def user_id_by_email(self, email):
        """(Slack user ID, error). "" for the ID, with a reason, when the email isn't
        in the workspace. Needs the users:read.email scope. The reason never holds the
        email: it goes to the job log."""
        body, error = _request(SLACK_API + "users.lookupByEmail?" +
                               urllib.parse.urlencode({"email": email}), self.headers)
        if error:
            return "", "slack.users.lookupByEmail " + error
        if body.get("ok"):
            return (body.get("user") or {}).get("id") or "", None
        code = body.get("error")
        if code == "users_not_found":
            return "", "no Slack user has the owner's email"
        return "", "slack.users.lookupByEmail: {}{}".format(
            code, " (the Slack app needs the users:read.email scope)"
            if code == "missing_scope" else "")

    def whisper(self, channel, user_id, thread_ts, text, blocks=None):
        """A message only `user_id` can see (chat.postEphemeral). False when Slack won't send one
        (the app isn't in the channel, say): the caller then posts it in the thread instead."""
        if blocks is not None:
            self.last_blocks = blocks
        if self.dry_run:
            return True
        payload = {"channel": channel, "user": user_id, "text": text,
                   "blocks": expanded(blocks) if blocks is not None else done_blocks(text)}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        body, _code = self._try("chat.postEphemeral", payload)
        return bool(body)

    def shared_channels(self, user_id, cursor):
        """One page of channels shared by the app and this Slack user."""
        params = {"user": user_id, "types": "public_channel,private_channel",
                  "exclude_archived": "true", "limit": SLACK_OPTIONS_MAX}
        if cursor:
            params["cursor"] = cursor
        body, error = _request(SLACK_API + "users.conversations?" +
                               urllib.parse.urlencode(params), self.headers)
        if error or not body or not body.get("ok"):
            problem = error or (body or {}).get("error") or "empty response"
            if problem == "missing_scope":
                problem = "the app needs channels:read for public channels and groups:read for private channels"
            raise StepError("Couldn't list Slack channels: {}.".format(problem))
        channels = {c["id"]: c.get("name") or c["id"] for c in body.get("channels", [])
                    if c.get("id") and not c.get("is_archived")}
        return channels, (body.get("response_metadata") or {}).get("next_cursor") or ""

    def bot_user_id(self):
        body, _code = self._try("auth.test", {})
        return (body or {}).get("user_id") or ""

    def user(self, user_id):
        body = self.call("users.info", {"user": user_id}) if user_id else None
        user = (body or {}).get("user") or {}
        profile = user.get("profile") or {}
        name = (profile.get("real_name") or user.get("real_name")
                or profile.get("display_name") or user.get("name") or "")
        return {"name": name.strip(), "email": profile.get("email") or ""}


# --------------------------------------------------------------------------
# Blocks
# --------------------------------------------------------------------------

def expanded(blocks):
    """The blocks with every section set to `expand`: Slack folds a long section into "Show more"
    unless it is told to show it all. Applied to every message that is posted or edited."""
    return [dict(b, expand=True) if isinstance(b, dict) and b.get("type") == "section"
            and "expand" not in b else b for b in blocks or []]


def _text(value, limit=SLACK_OPTION_TEXT):
    value = str(value)
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _option(text, value):
    return {"text": {"type": "plain_text", "text": _text(text)}, "value": value}


def _progress(step):
    number = STEPS.index(step) + 1
    left = len(STEPS) - number
    return {"type": "context", "elements": [{"type": "mrkdwn", "text":
            "Step {} of {}  ·  {} left after this".format(number, len(STEPS), left)}]}


def _error(error):
    return [{"type": "section", "text": {"type": "mrkdwn",
             "text": ":warning: " + error}}] if error else []


def _submit(action_id, key, label="Submit"):
    return {"type": "button", "action_id": action_id, "value": key, "style": "primary",
            "text": {"type": "plain_text", "text": label}}


def banner_blocks(banner_url):
    """The Genie Console banner as an image block, or nothing. Only an https URL
    is used: Slack must be able to fetch it, and a URL it can't load makes it
    reject the whole message."""
    url = str(banner_url or "").strip()
    if not url.lower().startswith("https://"):
        return []
    return [{"type": "image", "image_url": url, "alt_text": "Genie Console"}]


PERSONA_PICKERS = ("list", "carousel")      # the persona_picker input; blank = list


def persona_blocks(key, error="", banner_url="", picker="list"):
    """The persona step. picker = "list": a dropdown in an input block (full width: in an
    actions block it is squeezed narrow and the descriptions are cut off) and a Submit
    button. picker = "carousel": one card per persona, each with its own Choose button."""
    head = [
        *banner_blocks(banner_url),
        {"type": "section", "text": {"type": "mrkdwn",
         "text": "*What kind of genie do you want?*"}},
        _progress("persona"),
        *_error(error),
    ]
    if picker == "carousel":
        return head + [persona_carousel(key)]
    return head + [
        {"type": "input", "block_id": "gc_persona",
         "label": {"type": "plain_text", "text": "Persona"},
         "element": {"type": "static_select", "action_id": "gc_persona_select",
                     "placeholder": {"type": "plain_text", "text": "Pick a persona"},
                     "options": [_option("{} — {}".format(p["label"], p["about"]), p["key"])
                                 for p in PERSONAS]}},
        {"type": "actions", "elements": [_submit(ACTION_PERSONA, key)]},
    ]


def persona_carousel(key):
    """One card per persona. The button's value is "<draft key>|<persona>", so the click
    needs no dropdown state to know what was chosen."""
    return {"type": "carousel", "block_id": "gc_persona_cards", "elements": [
        {"type": "card", "block_id": "gc_persona_" + p["key"],
         "title": {"type": "mrkdwn", "text": "*{}*".format(p["label"])},
         "body": {"type": "mrkdwn", "text": p["about"]},
         "actions": [{"type": "button", "action_id": ACTION_PERSONA_PICK + "_" + p["key"],
                      "value": "{}|{}".format(key, p["key"]), "style": "primary",
                      "text": {"type": "plain_text", "text": "Choose " + p["label"]}}]}
        for p in PERSONAS[:10]]}


def _project_option(project):
    return _option(project["name"], json.dumps({"id": project["id"], "f": project["folder_id"]},
                                               separators=(",", ":")))


def project_page(projects, page):
    """(the projects on this page, the page actually shown, number of pages)."""
    pages = max(1, -(-len(projects) // SLACK_OPTIONS_MAX))
    page = min(max(0, page), pages - 1)
    start = page * SLACK_OPTIONS_MAX
    return projects[start:start + SLACK_OPTIONS_MAX], page, pages


def project_choice_id(project):
    return str(project.get("id") or "folder:{}".format(project.get("folder_id") or ""))


def projects_blocks(key, projects, page=0, selected=(), error=""):
    """One page of at most 100 projects -- Slack's limit for one select -- with
    buttons to move between pages. Picks already saved from any page are listed
    under the select and pre-checked when their page is shown again.

    The select is in an input block: full width, where a section accessory is
    squeezed into a narrow column. A multi-select is never allowed in an actions
    block; Slack rejects that message as invalid_blocks."""
    shown, page, pages = project_page(projects, page)
    picked_ids = {s.get("id") for s in selected}
    select = {"type": "multi_static_select", "action_id": "gc_projects_select",
              "placeholder": {"type": "plain_text", "text": "Pick projects"},
              "options": [_project_option(p) for p in shown]}
    initial = [_project_option(p) for p in shown if p["id"] in picked_ids]
    if initial:
        select["initial_options"] = initial

    buttons = [_submit(ACTION_PROJECTS, "{}|{}".format(key, page))]
    if page + 1 < pages:
        buttons.append({"type": "button", "action_id": ACTION_PROJECTS_NEXT,
                        "value": "{}|{}".format(key, page + 1),
                        "text": {"type": "plain_text", "text": "My project isn't listed ›"}})
    if page > 0:
        buttons.append({"type": "button", "action_id": ACTION_PROJECTS_PREV,
                        "value": "{}|{}".format(key, page - 1),
                        "text": {"type": "plain_text", "text": "‹ Previous projects"}})

    # The dropdown's search only covers the 100 projects on this page, and Slack's own "Nothing
    # could be found." can't be changed: with more than one page, say so in the label and a hint.
    projects_input = {"type": "input", "block_id": "gc_projects", "optional": True,
                      "label": {"type": "plain_text",
                                "text": "Projects (this page only)" if pages > 1 else "Projects"},
                      "element": select}
    if pages > 1:
        projects_input["hint"] = {"type": "plain_text", "text": (
            "Search only covers the projects on this page. Can't find yours? Click "
            "\"My project isn't listed ›\" for the next page.") if page + 1 < pages else (
            "Search only covers the projects on this page. Can't find yours? Click "
            "\"‹ Previous projects\" to go back a page.")}

    start = page * SLACK_OPTIONS_MAX
    status = "Projects {}–{} of {}".format(start + 1, start + len(shown), len(projects))
    if selected:
        # Capped: a context line over 3,000 characters is invalid_blocks.
        names = [_text(s.get("name") or str(s.get("id")), 60) for s in selected[:10]]
        more = len(selected) - len(names)
        status += "  ·  *Selected so far ({}):* {}{}".format(
            len(selected), ", ".join(names), " and {} more".format(more) if more > 0 else "")
    return [
        {"type": "section", "text": {"type": "mrkdwn",
         "text": "*Which Workato projects should it know about?*\n"
                 "Recipes, lookup tables and data tables in each are loaded."}},
        _progress("projects"),
        *_error(error),
        projects_input,
        {"type": "context", "elements": [{"type": "mrkdwn", "text": status}]},
        {"type": "actions", "elements": buttons},
    ]


def _text_input(block_id, label, hint, initial, multiline=False, max_length=PURPOSE_MAX,
                optional=False):
    # Slack rejects the whole message (invalid_blocks) when a placeholder
    # is over 150 characters, so it is capped here.
    element = {"type": "plain_text_input", "action_id": block_id + "_input",
               "placeholder": {"type": "plain_text", "text": _text(hint, PLACEHOLDER_MAX)}}
    if multiline:
        element.update({"multiline": True, "max_length": max_length})
    if initial:
        element["initial_value"] = initial
    block = {"type": "input", "block_id": block_id, "label":
             {"type": "plain_text", "text": label}, "element": element}
    if optional:
        block["optional"] = True
    return block


SKILL_MODES = (
    (SKILLS_ALL, "Create skills for all actions",
     "A lookup skill for every object Integra finds in the project"),
    (SKILLS_PICK, "Let me choose from a list",
     "Integra lists the skills it found, then builds only the ones you pick"),
    (SKILLS_NONE, "No skills",
     "A genie with no skills: it answers from its instructions and knowledge base. "
     "Skills can be added later from Manage."),
)


def skill_mode_block(selected):
    options = [{"text": {"type": "plain_text", "text": label},
                "description": {"type": "plain_text", "text": about}, "value": value}
               for value, label, about in SKILL_MODES]
    mode = skill_mode({"skill_mode": selected}, default=SKILLS_NONE)
    initial = next(option for option in options if option["value"] == mode)
    return {"type": "input", "block_id": "gc_skill_mode",
            "label": {"type": "plain_text", "text": "Which skills should Integra create?"},
            "element": {"type": "radio_buttons", "action_id": "gc_skill_mode_select",
                        "options": options, "initial_option": initial}}


def details_blocks(key, values, error=""):
    channel = {"type": "multi_conversations_select", "action_id": "gc_channel_select",
               "placeholder": {"type": "plain_text", "text": "Pick Slack channels"},
               "filter": {"include": ["public", "private"], "exclude_bot_users": True}}
    channels = values.get("channels", [values.get("channel")])
    initial = channel_ids(channels)
    if initial:
        channel["initial_conversations"] = initial
    # An input block, like the text fields: full width. As a section accessory
    # the picker is squeezed into a narrow column and the name is cut off.
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Name it and pick where it lives*"}},
        _progress("details"),
        *_error(error),
        _text_input("gc_name", "Genie name", "e.g. SFNS Troubleshooter", values.get("genie_name")),
        _text_input("gc_keyword", "Trigger keyword", "one word, e.g. SFNS",
                    values.get("invoke_keyword")),
        {"type": "input", "block_id": "gc_channel",
         "label": {"type": "plain_text", "text": "Slack channels"},
         "hint": {"type": "plain_text", "text": "The first selected channel becomes the primary channel."},
         "element": channel},
        _text_input("gc_purpose", "What should this genie do?",
                    "Who it helps, which records it looks up, and what questions it answers",
                    values.get("genie_purpose"), multiline=True),
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "_Example: Help the finance team find out why a Salesforce quote didn't become a "
         "NetSuite sales order: look up the quote by ID or number, check its sales order in "
         "NetSuite, and read the failed job._\nIntegra reads this and the project's recipes, "
         "then builds the genie and the skills it needs to look up live records."}]},
        skill_mode_block(values.get("skill_mode")),
        {"type": "actions", "elements": [_submit(ACTION_DETAILS, key, "Next")]},
    ]


def _doc_blocks(docs, picked):
    """The documents dropdown, in an input block like the projects one: a multi-select
    is never allowed in an actions block. Nothing when there are no documents to offer."""
    if not docs:
        return []
    picked = set(picked)
    labels, options = [_text(d["file_name"]) for d in docs], []
    for doc, label in zip(docs, labels):
        text = label
        if labels.count(label) > 1:
            # the same name twice: the end of the ID tells them apart
            suffix = " (…{})".format(doc["file_id"][-4:])
            text = _text(doc["file_name"], SLACK_OPTION_TEXT - len(suffix)) + suffix
        options.append(_option(text, doc["file_id"]))
    select = {"type": "multi_static_select", "action_id": "gc_kb_files_select",
              "placeholder": {"type": "plain_text", "text": "Pick documents"},
              "options": options}
    initial = [o for o in options if o["value"] in picked]
    if initial:
        select["initial_options"] = initial
    return [{"type": "input", "block_id": "gc_kb_files", "optional": True,
             "label": {"type": "plain_text", "text": "Documents to add"}, "element": select}]


def kb_blocks(key, values, error="", docs=()):
    """The knowledge base question. All the inputs are optional as far as Slack is
    concerned, so Skip works with them empty; Create checks them itself and says
    what is missing. docs ([{file_name, file_id}]) puts a dropdown of them under the
    description, with the IDs in values["kb_files"] shown as picked."""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text":
         "*Want to attach a knowledge base to this genie?*\n"
         "A knowledge base is reference material the genie can look things up in: FAQs, "
         "runbooks, how-to guides. Name it and say what it holds, then click *Create "
         "knowledge base*. Or click *Skip knowledge base* to carry on without one."}},
        _progress("kb"),
        *_error(error),
        _text_input("gc_kb_name", "Knowledge base name", "e.g. SFNS Support FAQs",
                    values.get("kb_name"), optional=True),
        _text_input("gc_kb_description", "Knowledge base description",
                    "What is in it and what it is for, e.g. How to resubmit a failed "
                    "quote and what each error code means",
                    values.get("kb_description"), multiline=True,
                    max_length=KB_DESCRIPTION_MAX, optional=True),
        _text_input("gc_kb_when", "When should the genie use it?",
                    "e.g. When someone asks how to resubmit a failed quote, or about a person "
                    "or rule this knowledge base covers",
                    values.get("kb_when"), multiline=True,
                    max_length=KB_WHEN_MAX, optional=True),
        *_doc_blocks(docs, values.get("kb_files") or []),
        {"type": "context", "elements": [{"type": "mrkdwn", "text": (
            "_The knowledge base is created in the genie's folder, then the documents you "
            "pick are added to it._" if docs else
            "_The knowledge base is created in the genie's folder; its content is added in "
            "Workato afterwards._")}]},
        {"type": "actions", "elements": [
            _submit(ACTION_KB_CREATE, key, "Create knowledge base"),
            {"type": "button", "action_id": ACTION_KB_SKIP, "value": key,
             "text": {"type": "plain_text", "text": "Skip knowledge base"}}]},
    ]


def integra_progress(state, stopped=False):
    """One line per Integra job, ticked off as the loop goes."""
    job, plan = state.get("job"), wanted(state)
    marker = ":x:" if stopped else LOADING_EMOJI
    lines = [(":white_check_mark: Read the project: {} skill{} to build{}".format(
                 len(plan), "" if len(plan) == 1 else "s",
                 " (planned by the console from the recipes: Integra gave no usable plan)"
                 if state.get("plan_by") == "console" else "") if plan and job != JOB_PLAN
              else ":white_check_mark: No skills to build" if job != JOB_PLAN
              else "{} Reading the project and planning skills".format(marker))]
    for index, skill in enumerate(state.get("plan") or []):
        if skill.get("state") == "skipped":
            continue
        name = _text(skill.get("name") or "skill {}".format(index + 1), 60)
        if skill.get("state") == "built":
            lines.append(":white_check_mark: " + name)
        elif skill.get("state") == "failed":
            lines.append(":x: {} (not built: {})".format(name, _text(skill.get("reason") or "", 80)))
        elif job == JOB_SKILL and index == state.get("next", 0) and state.get("fixing"):
            lines.append("{} Building {}: Integra is correcting its plan (round {})".format(
                marker, name, state["fixing"].get("round", 1)))
        elif job == JOB_SKILL and index == state.get("next", 0):
            lines.append("{} Building {}{}".format(marker, name, " (corrected plan, round {})".format(skill["fixed"])
                                                   if skill.get("fixed") else ""))
        else:
            lines.append(":white_small_square: " + name)
    if plan or job in (JOB_GENIE, JOB_DONE):
        lines.append({JOB_GENIE: "{} Creating the genie and attaching the skills".format(marker),
                      JOB_DONE: ":white_check_mark: Genie created"}.get(
                          job, ":white_small_square: Create the genie and attach the skills"))
    return "\n".join(lines)


# A skill that could not be built shows what went wrong on a grey line right under it. The `fail_detail`
# input = on | off, blank = on; off keeps the old card (the reason cut to 80 characters, in brackets).
FAIL_DETAIL_MODES = ("on", "off")
FAIL_DETAIL_DEFAULT = "on"
FAIL_DETAIL_CHARS = 280


def fail_detail_mode(value):
    """"on" or "off": the `fail_detail` input, blank = FAIL_DETAIL_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in FAIL_DETAIL_MODES else FAIL_DETAIL_DEFAULT


# Integra used to be retried INTEGRA_MAX_RETRIES times whatever went wrong. Some failures cannot get
# better by asking again: the genie's runtime has no recipe-editing tools (it said so ten times in a
# row), or a genie with that name already exists. The `integra_retry` input = old | smart, blank = old
# (nothing changes until it is set to smart): smart stops those at once (or after one try) with a
# plain next step; old keeps the ten retries for everything, as before.
RETRY_MODES = ("old", "smart")
RETRY_DEFAULT = "old"
# How Integra says its tools are missing varies with every run ("toolset", "session does not expose",
# "genie management tools are unavailable"...): TOOLS_ABSENT covers the wordings of 69 real messages
# (testdata/integra_errors_2026-12-08.json, each marked), and none of the real build errors there.
_ABSENT = (r"(not available|unavailable|not exposed|(did|does|do)n[o']?t expose|(did|does|do) not expose|"
           r"(did|does|do) not (include|provide|have)|(did|does|do)n'?t (include|provide|have)|\blacks?\b|"
           r"(is|are) missing|missing required|only exposed)")
_TOOL_KIND = r"(tools?|toolset|tool set|operations|actions|methods|calls|capabilities|edit flow)"
_TOOL_OWNER = (r"(genie_\w+|recipe_builder_\w+|builder|genie|editing|edit|mutation|write|management|recipe-builder|"
               r"creation|initialization)")
TOOLS_ABSENT = (r"\b" + _TOOL_OWNER + r"\b[^.]{0,80}?\b" + _TOOL_KIND + r"\b[^.]{0,140}?" + _ABSENT +
                r"|" + _ABSENT + r"[^.]{0,100}?\b(recipe[ -]builder|builder|editing|genie management|genie create|"
                r"genie_\w+|recipe_builder_\w+)" +
                r"|\bno genie management tool" +
                r"|\b(session|toolset|runtime|environment)\b[^.]{0,30}" + _ABSENT + r"[^.]{0,100}?\b(builder|genie)")
# (kind, retries allowed, what the error looks like, what to do next)
FAILURE_KINDS = (
    ("tools_missing", 0,
     re.compile(r"not available in this runtime|"
                r"tools?\b[^.]{0,60}in this runtime[^.]{0,40}(do|does) not include|"
                r"(builder|editing|edit)\b[^.]{0,40}\btools?\b[^.]{0,60}(not available|unavailable|do not include|"
                r"does not include|missing)|" + TOOLS_ABSENT, re.I),
     "Integra's runtime has no recipe-editing tools, so asking again cannot help. Check the "
     "Integra genie's model and tool settings in Workato, then click Try again."),
    ("genie_gone", 0,
     re.compile(r"genie not found|no longer exists in Workato", re.I),
     "The genie was deleted in Workato. Delete it from the console (Manage > Delete genie) or set it up again."),
    ("name_taken", 1,
     re.compile(r"name has already been taken|already (been taken|exists)", re.I),
     "A genie with this name already exists in Workato. Delete it or choose another name, then "
     "click Try again."),
    ("bad_parameter", 1,
     re.compile(r"invalid parameter", re.I),
     "Workato refused one of Integra's tool calls as malformed; asking again rarely helps."),
)


def retry_mode(value):
    """"old" or "smart": the `integra_retry` input, blank = RETRY_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in RETRY_MODES else RETRY_DEFAULT


def classify_failure(error, mode=RETRY_DEFAULT):
    """(kind, retries allowed, hint) for an Integra failure. kind is "" when it may be a passing
    problem: it gets all INTEGRA_MAX_RETRIES. In "old" mode everything is that."""
    if retry_mode(mode) == "smart":
        text = " ".join(str(error or "").split())
        for kind, retries, pattern, hint in FAILURE_KINDS:
            if pattern.search(text):
                return kind, retries, hint
    return "", INTEGRA_MAX_RETRIES, ""


def failure_text(error, tries, hint=""):
    """What the card says when the retries stop: how many were made, the last error, what to do."""
    head = "After {} automatic retr{}. ".format(tries, "y" if tries == 1 else "ies") if tries else ""
    return "{}Last error: {}{}".format(head, error, (" " + hint) if hint else "")


def not_built_note(failed, detail, name_limit=None):
    """The "Not built" line(s) of an end message. detail (`fail_detail` on): one line per skill, with
    up to FAIL_DETAIL_CHARS of its reason, less when many failed so the message stays inside Slack's
    3,000 characters. Off: the old single line, each reason cut to 80 characters."""
    names = [_text(s.get("name"), name_limit) if name_limit else str(s.get("name")) for s in failed]
    limit = max(80, min(FAIL_DETAIL_CHARS, 2400 // max(len(failed), 1) - 70)) if detail else 80
    parts = ["{} ({})".format(name, _text(" ".join(str(s.get("reason") or "").split()) if detail
                                          else s.get("reason") or "", limit))
             for name, s in zip(names, failed)]
    if detail:
        return "".join("\n:x: Not built: " + part for part in parts)
    return "\n:x: Not built: " + ", ".join(parts)


def integra_progress_blocks(state):
    """integra_progress as blocks: the same lines, but a skill that failed is a red cross and its name,
    with the actual error on a context line beneath it."""
    blocks, lines = [], []

    def flush():
        if lines:
            blocks.append({"type": "section", "expand": True,      # expand: Slack never folds it into "Show more"
                           "text": {"type": "mrkdwn", "text": "\n".join(lines)}})
            del lines[:]

    failed, tested = {}, {}
    plan = state.get("plan") or []
    for index, skill in enumerate(plan):
        if skill.get("state") == "failed":
            failed[_text(skill.get("name") or "skill {}".format(index + 1), 60)] = skill.get("reason")
        elif skill.get("state") == "built" and isinstance(skill.get("tested"), dict) and skill["tested"].get("text"):
            tested[_text(skill.get("name") or "skill {}".format(index + 1), 60)] = skill["tested"]
    for line in integra_progress(state).split("\n"):
        name = next((n for n in failed if line.startswith(":x: {} (not built:".format(n))), None)
        done = next((n for n in tested if line == ":white_check_mark: " + n), None)
        if done is not None:                         # what the test run of a built skill showed, on a grey line
            lines.append(line)
            flush()
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "{} {}".format(
                ":test_tube:" if tested[done].get("ok") else ":warning:",
                _text(tested[done]["text"], FAIL_DETAIL_CHARS + 120))}]})
            continue
        if name is None:
            lines.append(line)
            continue
        lines.append(":x: " + name)
        flush()
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       _text(" ".join(str(failed[name] or "no reason given").split()),
                             FAIL_DETAIL_CHARS)}]})
    flush()
    return blocks


# --- connections -----------------------------------------------------------
# The skills Integra builds each need a connection to the app they read (Salesforce, NetSuite...).
# Left alone Integra picks one itself. With the `connections` input = auto | off (blank = auto) the
# console reads which connections the project's own recipes use, and tells Integra to use the same ones:
# the most-used CONNECTED connection of each app, one per app for every skill (a disconnected one is never
# used). auto asks the person only when two connected ones are used by equally many recipes; ask = the
# older behaviour: ask, once, before any skill is built, whenever the recipes use SEVERAL connections for
# one app (a sandbox and production, say). off = nothing is read or sent, as before.
# The recipes are those in the project folders; when those folders hold none directly (recipes kept in
# subfolders), the setup's own recipe list (row "recipes", which covers subfolders) is read instead.
CONNECTIONS_MODES = ("auto", "quiet", "ask", "off")
CONNECTIONS_DEFAULT = "auto"
CONNECTIONS_ASK_MAX = 100          # options in one Slack select
CONFIG_RECIPES_MAX = 15            # recipes read one by one when the recipe list carries no connections
NOT_APP_PROVIDERS = ("logger", "clock", "scheduler", "callable", "utilities", "email", "rest")


def connections_mode(value):
    """"auto", "quiet", "ask" or "off": the `connections` input, blank = CONNECTIONS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in CONNECTIONS_MODES else CONNECTIONS_DEFAULT


def provider_label(provider):
    return str(provider or "").replace("_", " ").title()


def connections_line(state):
    """The connections chosen, as a context line for the building card ([] when none). Only with
    connections = ask (the earlier card): auto shows nothing, the person was told when they picked."""
    chosen = (state or {}).get("connections") or {}
    if not chosen or (state or {}).get("conn_mode") in ("auto", "quiet"):
        return []
    text = "  ·  ".join("{} → {}".format(provider_label(p), _text(c.get("name") or c.get("id") or "?", 40))
                        for p, c in sorted(chosen.items()))
    return [{"type": "context", "elements": [{"type": "mrkdwn", "text":
             ":electric_plug: *Connections:* " + _text(text, 900)}]}]


def connections_blocks(key, ask):
    """The "which connection?" card: one dropdown per app the recipes use several connections of,
    the most-used one ticked, then Continue. Each dropdown is an input block of its own."""
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text":
         "*Which connections should the skills use?*\nThe project's recipes use more than one "
         "connection for these apps. Every skill for an app uses the one you pick."}},
    ]
    for item in ask:
        options = [{"text": {"type": "plain_text", "text": _text(c["name"] or str(c["id"]))},
                    "value": str(c["id"])} for c in item["options"][:CONNECTIONS_ASK_MAX]]
        initial = next((o for o, c in zip(options, item["options"]) if str(c["id"]) == str(item["default"])),
                       options[0])
        blocks.append({"type": "input", "block_id": "gc_conn_" + item["provider"],
                       "label": {"type": "plain_text", "text": _text(provider_label(item["provider"]), 150)},
                       "element": {"type": "static_select", "action_id": "gc_conn_select",
                                   "options": options, "initial_option": initial}})
    blocks.append({"type": "actions", "elements": [_submit(ACTION_CONNECTIONS_PICK, key, "Continue")]})
    return blocks


def _config_connections(recipe):
    """[(provider, id or "", name)] for the app connections a recipe's config lists. A recipe's
    config entry names its provider and its connection (account_id): a number, or an object with
    the connection's name."""
    found = []
    for entry in (recipe or {}).get("config") or []:
        if not isinstance(entry, dict):
            continue
        provider = str(entry.get("provider") or entry.get("name") or "").strip().lower()
        if not provider or provider.startswith("workato") or provider in NOT_APP_PROVIDERS:
            continue
        account = entry.get("account_id")
        if isinstance(account, dict):
            cid, name = account.get("id"), account.get("name") or account.get("zip_name")
        else:
            cid, name = account, ""
        if cid in (None, "") and not name:
            continue
        found.append((provider, str(cid) if cid not in (None, "") else "", str(name or "")))
    return found


def recipe_connections(token, folder_ids, warnings, recipe_ids=None):
    """{provider: {(id, name): number of recipes using it}} for the recipes in these folders. The
    recipe list is read first; if it carries no connections the recipes are read one by one (at
    most CONFIG_RECIPES_MAX). When the folders hold no recipe directly (a project that keeps its
    recipes in subfolders), the recipes in recipe_ids are read one by one instead (same limit).
    Never raises: a failure is a warning."""
    headers = _workato_headers(token)
    recipes, any_config = [], False
    for folder in folder_ids:
        for page in range(1, PROJECT_PAGES + 1):
            body, error = _request(FOLDER_RECIPES_URL.format(folder, page), headers)
            if error:
                warnings.append("connections: list recipes of folder {}: {}".format(folder, _text(error, 160)))
                break
            batch = [r for r in _items(body, "items", "result", "data") if isinstance(r, dict)]
            recipes.extend(batch)
            if len(batch) < 100:
                break
    if not recipes and recipe_ids:
        recipes = [{"id": rid} for rid in recipe_ids]
    any_config = any(r.get("config") for r in recipes)
    if recipes and not any_config:
        recipes = [dict(r, **(recipe_version(token, r.get("id"))[0] or {}))
                   for r in recipes[:CONFIG_RECIPES_MAX] if r.get("id")]
    used = {}
    for recipe in recipes:
        for provider, cid, name in _config_connections(recipe):
            counts = used.setdefault(provider, {})
            counts[(cid, name)] = counts.get((cid, name), 0) + 1
    return used


def list_connections(token, warnings):
    """{provider: [{id, name, ok}]}: the workspace's connections, by app. ok is False for one whose
    authorization has failed. Empty (with a warning) when Workato won't list them."""
    headers, seen, by_provider = _workato_headers(token), set(), {}
    for page in range(1, PROJECT_PAGES + 1):
        body, error = _request(CONNECTIONS_URL.format(page), headers)
        if error:
            warnings.append("connections: " + _text(error, 160))
            break
        batch = [c for c in _items(body, "items", "result", "data") if isinstance(c, dict)]
        fresh = [c for c in batch if c.get("id") not in seen]
        seen.update(c.get("id") for c in fresh)
        for conn in fresh:
            provider = str(conn.get("provider") or conn.get("application") or "").strip().lower()
            # No field at all = Workato did not say: taken as fine. The field present but empty (null)
            # = a disconnected connection (Workato lists those with authorization_status null): not ok.
            raw = conn.get("authorization_status", "success")
            status = "disconnected" if raw is None else str(raw).strip().lower()
            if conn.get("connection_lost_at"):
                # 2026-12-08 live: a connection whose login dropped stays "success" here, with connection_lost_at set
                # (the recipe builder calls it "lost"); it cannot be used
                status = "lost"
            if provider and conn.get("id") is not None:
                by_provider.setdefault(provider, []).append(
                    {"id": str(conn["id"]), "name": str(conn.get("name") or ""),
                     "ok": status in ("success", "")})
        if len(batch) < 100 or not fresh:
            break
    return by_provider


NO_CONNECTION_APPS = ("workato_db_table",)     # skills on these need no connection


def plan_app(spec):
    """The app (connector key) a planned skill reads, lower case; "" when the plan does not say."""
    return str((spec or {}).get("connector") or (spec or {}).get("connection_provider") or "").strip().lower()


def plan_apps(entries):
    """{app} the planned skills read that need a connection; None (= every app, as before) when one of them does
    not say which app it reads (a plan from before the app was kept)."""
    apps = set()
    for entry in entries or []:
        app = str(entry.get("app") or "").strip().lower()
        if not app:
            return None
        if app not in NO_CONNECTION_APPS:
            apps.add(app)
    return apps


def choose_for_apps(apps, used, listed):
    """connections = auto (2026-12-08, the user's rule): for each app the chosen skills read, only WORKING connections
    (not failed, not lost). One = used without asking; several = the person picks from a dropdown of them all, the
    one most of the project's recipes use first and ticked; none = nothing sent for that app (a warning says so).
    Returns (chosen, ask, none)."""
    chosen, ask, none = {}, [], []
    for app in sorted(apps):
        working = [c for c in listed.get(app, []) if c.get("ok")]
        if not working:
            none.append(app)
            continue
        counts = {}
        for (cid, name), n in (used.get(app) or {}).items():
            match = next((c for c in working if c["id"] == cid or (name and c["name"].strip().lower() == name.strip().lower())), None)
            if match:
                counts[match["id"]] = counts.get(match["id"], 0) + n
        ranked = sorted(working, key=lambda c: (-counts.get(c["id"], 0), c["name"].lower()))
        if len(ranked) == 1:
            chosen[app] = {"id": ranked[0]["id"], "name": ranked[0]["name"]}
        else:
            ask.append({"provider": app, "options": [{"id": c["id"], "name": c["name"]} for c in ranked],
                        "default": ranked[0]["id"]})
    return chosen, ask, none


def choose_connections(used, listed, ask_when="several"):
    """(chosen, ask). chosen = {provider: {id, name}}: the most-used healthy connection of each app.
    ask = [{provider, options, default}] for the apps the person decides: with ask_when "several"
    (connections = ask) every app whose recipes use more than one healthy connection; with "tie"
    (connections = auto) only an app whose two most-used healthy connections are used equally often."""
    chosen, ask = {}, []
    for provider, counts in sorted(used.items()):
        known = listed.get(provider, [])
        by_id = {c["id"]: c for c in known}
        by_name = {c["name"].strip().lower(): c for c in known if c["name"]}
        candidates = {}                                    # connection id (or name) -> {id, name, n}
        for (cid, name), n in counts.items():
            match = by_id.get(cid) or by_name.get(name.strip().lower())
            if match and not match["ok"]:
                continue                                   # authorization failed: never offered
            ident = (match or {}).get("id") or cid
            entry = candidates.setdefault(ident or name, {"id": ident, "name": (match or {}).get("name") or name, "n": 0})
            entry["n"] += n
        if not candidates:
            continue
        ranked = sorted(candidates.values(), key=lambda c: -c["n"])
        top = ranked[0]
        chosen[provider] = {k: v for k, v in (("id", top["id"]), ("name", top["name"])) if v}
        undecided = len(ranked) > 1 and (ask_when != "tie" or ranked[0]["n"] == ranked[1]["n"])
        if undecided and all(c["id"] for c in ranked):
            options = [{"id": c["id"], "name": c["name"]} for c in ranked]
            options += [{"id": c["id"], "name": c["name"]} for c in known
                        if c["ok"] and c["id"] not in {o["id"] for o in options}]
            ask.append({"provider": provider, "options": options, "default": top["id"]})
    return chosen, ask


def no_skill_reason(input):
    """Why Integra's answer held no skill, with what it did say: its status, its summary, and a
    piece of skills_json when it sent something that couldn't be read as a skill."""
    status = " ".join(str(input.get("forge_status") or "").split())
    summary = " ".join(str(input.get("forge_summary") or "").split())
    raw = " ".join(str(input.get("forge_skills_json") or "").split())
    parts = ["Integra answered{} but returned no skill".format(" ({})".format(status) if status else "")]
    if summary:
        parts.append("it said: " + _text(summary, 150))
    if raw and raw not in ("[]", "{}", "null"):
        parts.append("skills_json had no skill with a handle: " + _text(raw, 100))
    elif not raw:
        parts.append("skills_json was empty")
    return "; ".join(parts)


def building_blocks(row, state=None, detail=False):
    """Posted when Integra starts and edited after every job, so the progress
    shows. Edited into a one-line result when the build finishes. detail=True puts the error of
    each skill that failed on a line of its own under it (see integra_progress_blocks)."""
    state = state or {"job": JOB_PLAN}
    progress = (integra_progress_blocks(state) if detail else
                [{"type": "section", "expand": True, "text": {"type": "mrkdwn",
                                                              "text": integra_progress(state)}}])
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text":
         "*Integra is building {}*".format(row.get("genie_name"))}},
        _progress("build"),
        *progress,
        *([{"type": "section", "text": {"type": "plain_text", "text":
           "Automatic retry {}/{}\nLast error: {}".format(
               state["retry_count"], INTEGRA_MAX_RETRIES, state["retry_error"])}}]
          if state.get("retry_error") else []),
        *connections_line(state),
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         ":coffee: This takes a few minutes. Please carry on with your work: "
         "I'll mention you here as soon as it's done."}]},
    ]


def plan_entries(state):
    """The planned skills as (value, name, about) for a picker: the value is the position in the plan."""
    return [(str(index), entry.get("name") or "skill {}".format(index + 1), entry.get("about") or "")
            for index, entry in enumerate(state.get("plan") or [])]


def skills_pick_blocks(key, entries, heading, action, button, error="", cancel=False, back=False,
                       skip=False):
    """A multi-select of skills, (value, name, about) each, with one button. Nothing is
    ticked at the start, so what is built or removed is only what the person chose.
    Slack holds 100 options in one select; the skills of a genie are far fewer."""
    options = []
    for value, name, about in entries[:SLACK_OPTIONS_MAX]:
        option = _option(name, value)
        if about:
            option["description"] = {"type": "plain_text", "text": _text(about, 75)}
        options.append(option)
    buttons = [_submit(action, key, button)]
    if skip:        # build the genie with none of the planned skills
        buttons.append({"type": "button", "action_id": ACTION_SKILLS_NONE, "value": key,
                        "text": {"type": "plain_text", "text": "No skills"}})
    if cancel:
        buttons.append({"type": "button", "action_id": ACTION_CANCEL, "value": key, "style": "danger",
                        "text": {"type": "plain_text", "text": "Cancel"}})
    if back:
        buttons.append({"type": "button", "action_id": ACTION_MANAGE_DONE, "value": key,
                        "text": {"type": "plain_text", "text": "Back"}})
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*{}*".format(heading)}},
        *_error(error),
        {"type": "input", "block_id": "gc_skills_pick",
         "label": {"type": "plain_text", "text": "Skills"},
         "element": {"type": "multi_static_select", "action_id": "gc_skills_pick_select",
                     "placeholder": {"type": "plain_text", "text": "Pick one or more"},
                     "options": options}},
        {"type": "actions", "elements": buttons},
    ]


def picked_values(ctx):
    """The values ticked in the clicked message's skills select, as a sorted list of ints."""
    chosen = _state(ctx.click["state"], "gc_skills_pick", "gc_skills_pick_select"
                    ).get("selected_options") or []
    return sorted({int(o["value"]) for o in chosen if str(o.get("value")).isdigit()})


def build_failed_blocks(key, row, error, progress=""):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text":
         ":warning: *Integra couldn't finish building {}*".format(row.get("genie_name"))}},
        _progress("build"),
        {"type": "section", "expand": True, "text": {"type": "plain_text", "text":
         _text(error or "Integra returned no genie.", 1500)}},
        *([{"type": "section", "expand": True, "text": {"type": "mrkdwn", "text": progress}}]
          if progress else []),
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "Try again carries on from the step that failed; finished steps are kept."}]},
        {"type": "actions", "elements": [
            _submit(ACTION_INTEGRA_RETRY, key, "Try again"),
            {"type": "button", "action_id": ACTION_CANCEL, "value": key, "style": "danger",
             "text": {"type": "plain_text", "text": "Cancel"}}]},
    ]


def _names(column_json, limit=6):
    items = _load_list(column_json)
    names = ", ".join(i.get("name") or str(i.get("id")) for i in items[:limit])
    more = len(items) - limit
    return (names + (" and {} more".format(more) if more > 0 else "")) or "none"


def code_list(items, limit=SUMMARY_LIST_MAX):
    """Assets as an aligned code block: IDs padded to one width, then the name.

        44594075  SFDC Quote To NetSuite Sales Order Sync
           43149  Genie Context Table
    """
    if not items:
        return "_none_"
    shown = items[:limit]
    width = max(len(str(i.get("id", ""))) for i in shown)
    lines = ["{}  {}".format(str(i.get("id", "")).rjust(width),
                             _text(i.get("name") or "", SUMMARY_NAME_MAX)) for i in shown]
    if len(items) > limit:
        lines.append("{}  … and {} more".format(" " * width, len(items) - limit))
    return "```" + "\n".join(lines) + "```"


def _mention(row):
    """'<@U123> ' for the person who started the setup, or '' if unknown."""
    creator = str(row.get("creator_id") or "").strip()
    return "<@{}> ".format(creator) if creator else ""


def confirm_channel_field(row):
    channels = setup_channels(row)
    label = "Channels ({})".format(len(channels)) if len(channels) > 1 else "Channel"
    return {"type": "mrkdwn", "text": "*{}*\n{}".format(label, channel_mentions(channels) or "_none_")}


def confirm_hint(row):
    kb = integra_state(row).get("kb") or {}
    destination = "the selected channels" if len(setup_channels(row)) > 1 else "the channel"
    return "Confirm {}starts the genie and its skill recipes, adds this app to {} and switches it on there.".format(
        "attaches the knowledge base, " if kb.get("id") else "", destination)


def confirm_message(key, row):
    """(blocks, attachments). The summary goes in a coloured attachment, split
    into small blocks: Slack folds one long section behind "Show more", so no
    single block here is allowed to get long."""
    persona = PERSONA_BY_KEY.get(row.get("persona"), {}).get("label", row.get("persona"))
    handle = row.get("id") or ""
    summary = [
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": "*Genie*\n<{}|{}>".format(GENIE_URL.format(handle),
                                                                 row.get("genie_name"))
             if handle else "*Genie*\n{}".format(row.get("genie_name"))},
            {"type": "mrkdwn", "text": "*Keyword*\n`{}`".format(row.get("invoke_keyword"))},
            confirm_channel_field(row),
            {"type": "mrkdwn", "text": "*Persona*\n{}".format(persona)},
        ]},
    ]
    skills = [{"id": s.get("recipe_id") or s.get("handle"), "name": s.get("name")}
              for s in _load_list(row.get("skills"))]
    kb = integra_state(row).get("kb") or {}
    sections = [("Skills built by Integra", skills)]
    if kb.get("id"):
        name = kb.get("name") or ""
        if kb.get("attach") == "done":
            name += " · {} document{}".format(kb.get("files"), "" if kb.get("files") == 1 else "s")
        elif kb.get("attach") == "failed":
            name += " · documents not attached"
        sections.append(("Knowledge base", [{"id": kb["id"], "name": name}]))
    sections += [("Projects", _load_list(row.get("workato_projects"))),
                 ("Recipes", _load_list(row.get("recipes"))),
                 ("Lookup tables", _load_list(row.get("lookup_tables"))),
                 ("Data tables", _load_list(row.get("data_tables")))]
    for label, items in sections:
        summary.append({"type": "section", "expand": True, "text": {"type": "mrkdwn", "text":
                        "*{} ({})*\n{}".format(label, len(items), code_list(items))}})
    failed = [e for e in integra_state(row).get("plan") or [] if e.get("state") == "failed"]
    if failed:      # right after the built skills (summary[0] is the genie, [1] the skills)
        summary.insert(2, {"type": "section", "expand": True, "text": {"type": "mrkdwn", "text":
                           "*Not built ({})*\n{}".format(len(failed), "\n".join(
                               ":x: {} ({})".format(_text(e.get("name"), 60),
                                                    _text(e.get("reason") or "", 100))
                               for e in failed))}})
    summary.append({"type": "context", "elements": [{"type": "mrkdwn", "text": confirm_hint(row)}]})

    blocks = [
        # The mention is what notifies the creator: Integra can take minutes,
        # and editing a message never notifies anyone, only a new post does.
        {"type": "section", "text": {"type": "mrkdwn", "text":
         "{}*{} is ready.* Have a look, then switch it on.".format(
             _mention(row), row.get("genie_name"))}},
        _progress("confirm"),
        {"type": "actions", "elements": [
            _submit(ACTION_CONFIRM, key, "Confirm"),
            {"type": "button", "action_id": ACTION_CANCEL, "value": key, "style": "danger",
             "text": {"type": "plain_text", "text": "Cancel"}}]},
    ]
    attachments = [{"color": SUMMARY_COLOR, "fallback": "Genie summary", "blocks": summary}]
    return blocks, attachments


def _cell(text, bold=False, code=False):
    """One table cell: rich text, since that is what a table block takes."""
    style = {k: True for k, on in (("bold", bold), ("code", code)) if on}
    element = {"type": "text", "text": text or " "}
    if style:
        element["style"] = style
    return {"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [element]}]}


def summary_table(row):
    """The confirm summary as one table block (Slack allows one table per message): a row
    per skill, knowledge base, project, recipe, lookup table and data table."""
    kb = integra_state(row).get("kb") or {}
    groups = [("Skill", [(s.get("name"), s.get("recipe_id") or s.get("handle"))
                         for s in _load_list(row.get("skills"))])]
    groups.append(("Not built", [(e.get("name"), e.get("reason")) for e in
                                 integra_state(row).get("plan") or [] if e.get("state") == "failed"]))
    if kb.get("id"):
        note = {"done": "{} document{}".format(kb.get("files"), "" if kb.get("files") == 1 else "s"),
                "failed": "documents not attached"}.get(kb.get("attach"), "")
        groups.append(("Knowledge base", [(kb.get("name"), note or kb["id"])]))
    for label, column in (("Project", "workato_projects"), ("Recipe", "recipes"),
                          ("Lookup table", "lookup_tables"), ("Data table", "data_tables")):
        groups.append((label, [(i.get("name"), i.get("id")) for i in _load_list(row.get(column))]))
    rows = [[_cell("Type", bold=True), _cell("Name", bold=True), _cell("ID / note", bold=True)]]
    for label, items in groups:
        for name, ident in items[:SUMMARY_LIST_MAX]:
            rows.append([_cell(label), _cell(_text(name or "", SUMMARY_NAME_MAX)),
                         _cell(_text(str(ident or ""), 100), code=True)])
        if len(items) > SUMMARY_LIST_MAX:
            rows.append([_cell(label), _cell("… and {} more".format(len(items) - SUMMARY_LIST_MAX)),
                         _cell(" ")])
    return {"type": "table", "rows": rows}


def summary_groups(row):
    """What the confirm step lists, as (title, second column, [(name, id or note)]): skills, those
    not built, the knowledge base, then the project's assets. Empty groups are left out, except
    Projects."""
    kb = integra_state(row).get("kb") or {}
    groups = [("Skills", "ID", [(s.get("name"), s.get("recipe_id") or s.get("handle"))
                                for s in _load_list(row.get("skills"))]),
              ("Not built", "Reason", [(e.get("name"), e.get("reason")) for e in
                                       integra_state(row).get("plan") or []
                                       if e.get("state") == "failed"])]
    if kb.get("id"):
        note = {"done": "{} document{}".format(kb.get("files"), "" if kb.get("files") == 1 else "s"),
                "failed": "documents not attached"}.get(kb.get("attach"), "")
        groups.append(("Knowledge base", "ID / note", [(kb.get("name"), note or kb["id"])]))
    for title, column in (("Projects", "workato_projects"), ("Recipes", "recipes"),
                          ("Lookup tables", "lookup_tables"), ("Data tables", "data_tables")):
        groups.append((title, "ID", [(i.get("name"), i.get("id")) for i in _load_list(row.get(column))]))
    return [g for g in groups if g[2] or g[0] == "Projects"]


def _raw(text):
    return {"type": "raw_text", "text": str(text) if str(text or "").strip() else "—"}


def summary_tables(row):
    """One data_table block per kind of thing, captioned with its name and count, so a long list
    of recipes has a table of its own. Every item is shown up to SUMMARY_TABLE_ROWS rows; past
    that the last row says how many more."""
    tables = []
    for title, second, items in summary_groups(row):
        room = SUMMARY_TABLE_ROWS - 1               # the header row takes one
        shown = items if len(items) <= room else items[:room - 1]
        rows = [[_raw("Name"), _raw(second)]]
        rows += [[_raw(_text(name or "", 120)), _raw(_text(ident or "", 100))] for name, ident in shown]
        if len(shown) < len(items):
            rows.append([_raw("… and {} more".format(len(items) - len(shown))), _raw("")])
        tables.append({"type": "data_table", "caption": "{} ({})".format(title, len(items)),
                       "rows": rows})
    return tables


def confirm_message_sections(key, row):
    """(blocks, attachments) like confirm_message_table, but with a table of its own for each
    kind of thing instead of one combined table."""
    blocks, attachments = confirm_message_table(key, row)
    at = next(i for i, b in enumerate(blocks) if b.get("type") == "table")
    blocks[at:at + 1] = summary_tables(row)
    return blocks, attachments


def confirm_message_table(key, row):
    """(blocks, attachments) like confirm_message, with the summary as a table. A table
    block can't go in an attachment, so everything is in the message and attachments is None."""
    persona = PERSONA_BY_KEY.get(row.get("persona"), {}).get("label", row.get("persona"))
    handle = row.get("id") or ""
    blocks = [
        # The mention is what notifies the creator: Integra can take minutes,
        # and editing a message never notifies anyone, only a new post does.
        {"type": "section", "text": {"type": "mrkdwn", "text":
         "{}*{} is ready.* Have a look, then switch it on.".format(
             _mention(row), row.get("genie_name"))}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": "*Genie*\n<{}|{}>".format(GENIE_URL.format(handle),
                                                                 row.get("genie_name"))
             if handle else "*Genie*\n{}".format(row.get("genie_name"))},
            {"type": "mrkdwn", "text": "*Keyword*\n`{}`".format(row.get("invoke_keyword"))},
            confirm_channel_field(row),
            {"type": "mrkdwn", "text": "*Persona*\n{}".format(persona)},
        ]},
        summary_table(row),
        {"type": "context", "elements": [{"type": "mrkdwn", "text": confirm_hint(row)}]},
        _progress("confirm"),
        {"type": "actions", "elements": [
            _submit(ACTION_CONFIRM, key, "Confirm"),
            {"type": "button", "action_id": ACTION_CANCEL, "value": key, "style": "danger",
             "text": {"type": "plain_text", "text": "Cancel"}}]},
    ]
    return blocks, None


def draft_skills(skills):
    """Skills Integra could only save as a draft (recipe_builder_push returned
    target_system DRAFT): unusable until someone clicks Save in the editor."""
    return [s for s in _load_list(skills)
            if str(s.get("save_status") or "").strip().upper() == "DRAFT"]


def done_blocks(text):
    return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]


def is_loading_line(block):
    """A "please wait" line that loading_blocks added."""
    elements = block.get("elements") or [] if isinstance(block, dict) and block.get("type") == "context" else []
    return bool(elements) and str((elements[0] or {}).get("text") or "").startswith(LOADING_EMOJI)


def loading_blocks(blocks, text):
    """The clicked message with every input and button taken out and a loading
    line in their place: it shows the click landed and cannot be clicked twice. A loading line already there (the
    same click delivered again) is replaced, never added to (2026-12-08 live: three 'Skipping the knowledge base...')."""
    kept = [b for b in blocks
            if b.get("type") in ("section", "context", "header", "divider")
            and "accessory" not in b and not is_loading_line(b)]
    return kept + [{"type": "context", "elements": [
        {"type": "mrkdwn", "text": "{} {}".format(LOADING_EMOJI, text)}]}]


# --------------------------------------------------------------------------
# Managing a genie that exists
# --------------------------------------------------------------------------

def _owner_ids(row):
    """Slack IDs of the people who own the genie's projects (from the stored mentions)."""
    ids = []
    for project in _load_list(row.get("workato_projects")):
        mention = str((project.get("owner") or {}).get("mention") or "")
        if re.fullmatch(r"<@[UW][A-Z0-9]+>", mention) and mention[2:-1] not in ids:
            ids.append(mention[2:-1])
    return ids


def manager_ids(row):
    """Who may change a genie: whoever created it, and its project owners. Nobody else."""
    ids = [str(row.get("creator_id") or "").strip()] + _owner_ids(row)
    return [i for n, i in enumerate(ids) if i and i not in ids[:n]]


def is_creator(row, user_id):
    """True for the person who created the genie, and nobody else (not even a project owner)."""
    creator = str(row.get("creator_id") or "").strip()
    return bool(creator) and creator == str(user_id or "").strip()


def delete_confirm_blocks(key, row):
    """Are you sure? Deleting removes the genie's row from the console table."""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text":
         ":warning: *Delete {}?*\nIts row is removed from the console table, so it stops answering in "
         "all its Slack channels and is removed from their Manage lists. The genie and its skills in Workato are not "
         "touched. If you only want it quiet for a while, use *Pause genie* instead.".format(
             genie_link(row))}},
        {"type": "actions", "elements": [
            {"type": "button", "action_id": ACTION_DELETE_APPLY, "value": key, "style": "danger",
             "text": {"type": "plain_text", "text": "Yes, delete it"}},
            {"type": "button", "action_id": ACTION_MANAGE_DONE, "value": key,
             "text": {"type": "plain_text", "text": "Back"}}]},
    ]


def chooser_blocks(key, genies):
    """GENIECONFIG typed where a genie already lives: manage one of them, or make another.
    Every Manage button is in an actions block of its own: Slack rejects a block (invalid_blocks)
    whose buttons share an action_id, and they all must carry the same one."""
    names = ", ".join("*{}* (`{}`)".format(g.get("genie_name"), g.get("invoke_keyword"))
                      for g in genies[:4])
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text":
         "*This channel already has {}: {}*\nManage one, or create a new one.".format(
             "a genie" if len(genies) == 1 else "{} genies".format(len(genies)), names)}},
    ]
    for g in genies[:4]:
        blocks.append({"type": "actions", "elements": [
            {"type": "button", "action_id": ACTION_MANAGE, "value": g.get("record_key"),
             "text": {"type": "plain_text", "text": _text("Manage {}".format(
                 g.get("genie_name") or g.get("invoke_keyword")), 70)}}]})
    blocks.append({"type": "actions", "elements": [_submit(ACTION_NEW, key, "Create a new genie")]})
    return blocks


CHOOSER_MAX = 8      # genies listed on the chooser: four blocks each, and a message holds 50


def genie_facts(genie, creators=None):
    """One line about a genie for the chooser: persona, skills, knowledge base, who made it, when. The maker is the name
    stored on the genie, else the name looked up in Slack for its creator_id (`creators`: {Slack ID: name}); a name, not a
    mention, so showing the chooser pings nobody."""
    skills = _load_list(genie.get("skills"))
    creator = str(genie.get("creator_name") or (creators or {}).get(str(genie.get("creator_id") or "")) or "").strip()
    kb = integra_state(genie).get("kb") or {}
    persona = PERSONA_BY_KEY.get(genie.get("persona"), {}).get("label") or genie.get("persona")
    made = str(genie.get("created_at") or "")[:10]
    facts = [":double_vertical_bar: paused" if genie.get("status") == STATUS_PAUSED else "",
             persona,
             "{} skill{}".format(len(skills), "" if len(skills) == 1 else "s") if skills else "no skills",
             ("knowledge base: " + _text(kb.get("name") or kb["id"], 40)) if kb.get("id") else "",
             "made by {}{}".format(_text(creator, 40), " on " + made if made else "")
             if creator else ("made " + made if made else "")]
    return "  ·  ".join(f for f in facts if f)


def chooser_blocks_new(key, genies, creators=None):
    """The screen for GENIECONFIG typed where a genie already lives. A heading, then a block per
    genie -- its name (linked), keyword and a line of facts, with its own Manage button beneath --
    and Create a new genie at the end. Manage buttons sit in separate actions blocks: Slack
    rejects (invalid_blocks) buttons that share an action_id inside one block."""
    shown = genies[:CHOOSER_MAX]
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*{}*\n{}".format(
            "This channel already has a genie" if len(genies) == 1 else
            "This channel already has {} genies".format(len(genies)),
            "Manage it, or set up another one." if len(genies) == 1 else
            "Manage one of them, or set up another.")}},
    ]
    for genie in shown:
        blocks += [
            {"type": "divider"},
            {"type": "section", "text": {"type": "mrkdwn", "text": "*{}*  ·  keyword `{}`".format(
                genie_link(genie), genie.get("invoke_keyword"))}},
            *([{"type": "context", "elements": [{"type": "mrkdwn", "text": genie_facts(genie, creators)}]}]
              if genie_facts(genie, creators) else []),
            {"type": "actions", "elements": [
                {"type": "button", "action_id": ACTION_MANAGE, "value": genie.get("record_key"),
                 "text": {"type": "plain_text", "text": "Manage " + _text(
                     genie.get("genie_name") or genie.get("invoke_keyword"), 50)}}]},
        ]
    blocks.append({"type": "divider"})
    if len(genies) > len(shown):
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       "…and {} more not shown here.".format(len(genies) - len(shown))}]})
    blocks += [
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "Only the person who made a genie, or the owner of its projects, can manage it."}]},
        {"type": "actions", "elements": [_submit(ACTION_NEW, key, "Create a new genie")]},
    ]
    return blocks


def creator_names(ctx, genies):
    """{Slack ID: name} of the people who made the genies shown on the chooser and have no name stored (older genies),
    looked up once each. Never raises: a person who can't be looked up just has no name on the card."""
    names = {}
    try:
        for genie in genies[:CHOOSER_MAX]:
            person = str(genie.get("creator_id") or "").strip()
            if person and not genie.get("creator_name") and person not in names:
                names[person] = str((ctx.slack.user(person) or {}).get("name") or "").strip()
    except Exception as exc:                                                  # noqa: BLE001
        ctx.warnings.append("chooser: could not look up who made a genie: " + _text(repr(exc), 120))
    return {k: v for k, v in names.items() if v}


def post_chooser(ctx, key, genies):
    """The chooser in the look asked for (look = old keeps the first version). If Slack refuses
    the new one, the old one is posted and the reason goes in warnings."""
    if str(ctx.input.get("look") or "").strip().lower() != "old":
        try:
            ctx.post("This channel already has a genie", chooser_blocks_new(key, genies, creator_names(ctx, genies)))
            return
        except StepError as exc:
            ctx.warnings.append("the new chooser was refused, posted the old one: {}".format(exc))
            ctx.slack.errors = []
    ctx.post("This channel already has a genie", chooser_blocks(key, genies))


def doc_state(doc):
    return doc.get("synced_at") or "not synced yet"


def manage_blocks(key, row, docs, note=""):
    """The manage card: what the genie is, what its knowledge base holds and when it was last
    synced, with the things a person can do."""
    def heading(label, level):
        return {"type": "header", "level": level,
                "text": {"type": "plain_text", "text": _text(label, 150)}}

    def button(action, label, emoji, style=None):
        element = {"type": "button", "action_id": action, "value": key,
                   "text": {"type": "plain_text", "text": ":{}: {}".format(emoji, label), "emoji": True},
                   "accessibility_label": label}
        if style:
            element["style"] = style
        return element

    kb = integra_state(row).get("kb") or {}
    synced = [d["synced_at"] for d in docs if d.get("synced_at")]
    failed = [d for d in docs if d.get("status") == "failed"]
    if kb.get("id"):
        kb_line = "{} · {} document{} · last synced {}".format(
            kb_link(kb), len(docs), "" if len(docs) == 1 else "s",
            max(synced) if synced else "never")
        if failed:
            kb_line += "\n:warning: {} could not be synced: {}".format(
                len(failed), ", ".join(_text(d.get("file_name") or d.get("file_id"), 40)
                                       for d in failed[:3]))
        if not docs:
            kb_line += "\n_No documents are registered for it here, so there is nothing to sync._"
    else:
        kb_line = "_none_"
    purpose = _text(" ".join(str(row.get("genie_purpose") or "").split()), 500)
    projects = _load_list(row.get("workato_projects"))
    content_actions = []
    if kb.get("id") and docs:
        content_actions.append(button(ACTION_RESYNC, "Resync knowledge base", "restart", "primary"))
    if kb.get("id"):
        content_actions.append(button(ACTION_DOCS, "Add documents", "document"))
    elif MANAGE_KB_ADD:
        content_actions.append(button(ACTION_KB_ADD, "Add knowledge base", "library"))
    content_actions.append(button(ACTION_DESC, "Edit description", "apple_pencil"))

    scope_actions = []
    if row.get("status") in (STATUS_ACTIVE, STATUS_PAUSED) and row.get("id"):
        scope_actions.extend([button(ACTION_CHANNELS, "Add to channel", "slack"),
                              button(ACTION_PROJECTS_ADD, "Add projects", "workato")])
        if projects:
            scope_actions.append(button(ACTION_PROJECTS_REMOVE, "Remove projects", "delete"))

    skills = _load_list(row.get("skills"))
    skill_actions = [button(ACTION_SKILLS_ADD, "Add skills", "ai-sparkle")]
    if skills:
        skill_actions.append(button(ACTION_SKILLS_REMOVE, "Remove skills", "high-gear"))
    if MANAGE_INSTRUCTIONS and str(row.get("id") or "").startswith("gin-") and row.get("status") in (STATUS_ACTIVE, STATUS_PAUSED):
        skill_actions.append(button(ACTION_INSTR, "Edit job instructions", "memo"))

    lifecycle_actions = []
    paused = row.get("status") == STATUS_PAUSED
    if MANAGE_LIFECYCLE and is_creator(row, MANAGE_VIEWER):
        lifecycle_actions = [button(ACTION_RESUME, "Resume genie", "green-triangle") if paused else
                             button(ACTION_PAUSE, "Pause genie", "pause_button"),
                             button(ACTION_DELETE, "Delete genie", "blob-trash", "danger")]
    blocks = [heading(row.get("genie_name") or "Genie", 1)]
    details = []
    if row.get("invoke_keyword"):
        details.append("Keyword `{}`".format(row["invoke_keyword"]))
    if row.get("channel"):
        details.append("Primary channel <#{}>".format(row["channel"]))
    if paused:
        details.append(":double_vertical_bar: *paused*")
    if row.get("id"):
        details.append(_link(GENIE_URL.format(row["id"]), "Open in Workato"))
    if details:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "  ·  ".join(details)}]})
    for label, body in (("Description", purpose or "_none_"),
                        ("Projects ({})".format(len(projects)), project_links(projects)),
                        ("Skills ({})".format(len(skills)), _names(skills, 8)),
                        ("Knowledge Base", kb_line)):
        blocks.append(heading(label, 2))
        blocks.extend(done_blocks(body))
    if note:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": note}]})
    # Slack collapses long rows behind a "+ more" button. Give each group its own row.
    blocks.extend({"type": "actions", "elements": actions}
                  for actions in (content_actions, scope_actions, skill_actions, lifecycle_actions) if actions)
    return blocks


def manage_project_blocks(key, projects, page, adding, error=""):
    shown, page, pages = project_page(projects, page)
    open_action = ACTION_PROJECTS_ADD if adding else ACTION_PROJECTS_REMOVE
    apply_action = ACTION_PROJECTS_ADD_APPLY if adding else ACTION_PROJECTS_REMOVE_APPLY
    verb = "Add" if adding else "Remove"
    blocks = done_blocks("*{} Workato projects*".format(verb)) + _error(error)
    blocks.append({"type": "input", "block_id": "gc_projects", "optional": True,
                   "label": {"type": "plain_text", "text": "Projects"},
                   "element": {"type": "multi_static_select", "action_id": "gc_projects_select",
                               "placeholder": {"type": "plain_text", "text": "Pick projects"},
                               "options": [_option(p.get("name") or project_choice_id(p), project_choice_id(p))
                                           for p in shown]}})
    if pages > 1:
        blocks.extend(done_blocks("Page {} of {}. Apply your selections before changing pages.".format(page + 1, pages)))
        for target, label in ((page - 1, "Previous projects"), (page + 1, "Next projects")):
            if 0 <= target < pages:
                blocks.append({"type": "actions", "elements": [
                    _submit(open_action, "{}|{}".format(key, target), label)]})
    blocks.append({"type": "actions", "elements": [
        _submit(apply_action, "{}|{}".format(key, page), verb + " selected projects"),
        {"type": "button", "action_id": ACTION_MANAGE_DONE, "value": key,
         "text": {"type": "plain_text", "text": "Back"}}]})
    return blocks


def channel_picker_blocks(key, channels, cursor, next_cursor):
    if channels:
        text = "Choose another channel for this genie."
    elif next_cursor:
        text = "No eligible channels on this page."
    else:
        text = "No eligible channels here. Invite the Slack app to a channel you belong to, then reopen the picker."
    blocks = done_blocks(text)
    if channels:
        options = [_option("#" + name, channel) for channel, name in
                   sorted(channels.items(), key=lambda item: (item[1].casefold(), item[0]))]
        blocks.append({"type": "actions", "block_id": "gc_channel_picker", "elements": [
            {"type": "static_select", "action_id": "gc_channel_pick", "options": options,
             "placeholder": {"type": "plain_text", "text": "Select a channel"}},
            _submit(ACTION_CHANNELS_SAVE, key + "|" + cursor, "Add channel"),
        ]})
    if cursor:
        blocks.append({"type": "actions", "elements": [_submit(ACTION_CHANNELS, key, "First page")]})
    if next_cursor:
        blocks.append({"type": "actions", "elements": [
            _submit(ACTION_CHANNELS, key + "|" + next_cursor, "More channels")]})
    return blocks


def docs_form_blocks(key, offered, registered, error=""):
    """Pick documents to add to the knowledge base. Only files that are not in it yet are
    offered (`registered` = the IDs that are), so there is nothing to untick: a document
    already in the knowledge base stays until it is removed in Workato."""
    new = [d for d in offered if d["file_id"] not in registered]
    head = {"type": "section", "text": {"type": "mrkdwn", "text":
            "*Add documents to the knowledge base*\n{}".format(
                "Pick what to add, then *Save and sync*. Every document, old and new, is "
                "synced again." if new else
                "_No new documents were found in the Drive folder: everything in it is "
                "already in this knowledge base._")}}
    buttons = ([_submit(ACTION_DOCS_SAVE, key, "Save and sync")] if new else []) + [
        {"type": "button", "action_id": ACTION_MANAGE_DONE, "value": key,
         "text": {"type": "plain_text", "text": "Back"}}]
    return [head, *_error(error), *_doc_blocks(new, ()), {"type": "actions", "elements": buttons}]


def kb_add_form_blocks(key, values, error="", docs=()):
    """Add a knowledge base to a genie that has none. The same three questions and documents
    dropdown as the setup step (the same block and action ids, so they are read the same way),
    but every field is required here and Back returns to the manage card."""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text":
         "*Add a knowledge base*\n"
         "Reference material the genie can look things up in: FAQs, runbooks, how-to guides. "
         "Name it and say what it holds, then click *Create knowledge base*. It is made in "
         "the genie's folder and put on the genie straight away."}},
        *_error(error),
        _text_input("gc_kb_name", "Knowledge base name", "e.g. SFNS Support FAQs",
                    values.get("kb_name")),
        _text_input("gc_kb_description", "Knowledge base description",
                    "What is in it and what it is for, e.g. How to resubmit a failed "
                    "quote and what each error code means",
                    values.get("kb_description"), multiline=True, max_length=KB_DESCRIPTION_MAX),
        _text_input("gc_kb_when", "When should the genie use it?",
                    "e.g. When someone asks how to resubmit a failed quote, or about a person "
                    "or rule this knowledge base covers",
                    values.get("kb_when"), multiline=True, max_length=KB_WHEN_MAX),
        *_doc_blocks(docs, values.get("kb_files") or []),
        {"type": "context", "elements": [{"type": "mrkdwn", "text": (
            "_The documents you pick are added to it and synced._" if docs else
            "_It starts empty: add documents afterwards with *Add documents*, or in Workato._")}]},
        {"type": "actions", "elements": [
            _submit(ACTION_KB_ADD_SAVE, key, "Create knowledge base"),
            {"type": "button", "action_id": ACTION_MANAGE_DONE, "value": key,
             "text": {"type": "plain_text", "text": "Back"}}]},
    ]


def description_form_blocks(key, purpose, error=""):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Edit the genie's description*"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "A short summary of what the genie is for. It is shown in Workato and sent with every question. The long "
         "instructions the genie follows (its job, skills, knowledge) are under *Edit job instructions*."}]},
        *_error(error),
        _text_input("gc_purpose", "What should this genie do?",
                    "Who it helps, which records it looks up, and what questions it answers",
                    purpose, multiline=True),
        {"type": "actions", "elements": [
            _submit(ACTION_DESC_SAVE, key, "Save"),
            {"type": "button", "action_id": ACTION_MANAGE_DONE, "value": key,
             "text": {"type": "plain_text", "text": "Back"}}]},
    ]


def description_confirm_blocks(key, old, new):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Apply this description?*"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Now*\n{}\n*New*\n{}".format(
            _text(" ".join(str(old or "").split()), 700) or "_none_",
            _text(" ".join(new.split()), 700))}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "It is saved in the table, set as the genie's description in Workato, and sent to the "
         "genie with every question. The genie's instructions are not touched, so any change made "
         "to them in Workato stays."}]},
        {"type": "actions", "elements": [
            _submit(ACTION_DESC_APPLY, key, "Apply"),
            {"type": "button", "action_id": ACTION_MANAGE_DONE, "value": key,
             "text": {"type": "plain_text", "text": "Cancel"}}]},
    ]


def _plain_button(action, key, label, style=None):
    element = {"type": "button", "action_id": action, "value": key, "text": {"type": "plain_text", "text": label}}
    if style:
        element["style"] = style
    return element


def instr_picker_blocks(key, segments, note="", error=""):
    """The instructions editor's first card: pick the part to edit, or get the whole text as a file."""
    units = edit_units(segments)
    total = len(join_instructions(segments))
    options = [_option(label, str(number)) for number, (_index, label) in enumerate(units[:INSTR_PICK_MAX])]
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "*Edit the genie's job instructions*"}},
              {"type": "context", "elements": [{"type": "mrkdwn", "text":
               "{} parts · {:,} characters, read from Workato just now. Only the part you pick changes: its heading, "
               "the other parts and the console's marker lines stay exactly as they are.".format(len(units), total)}]}]
    if units and not any(section_kind(segments[i]["title"]) == "skills" for i, _l in units):
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       "These instructions have no skills part. *Update skills & knowledge* builds one from the skills attached to the "
                       "genie (and a knowledge-base part, when it has a knowledge base). You see the change before it is saved."}]})
    if any("knowledge base" in label.lower() for _index, label in units):
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                       "The knowledge-base part is written again from the knowledge base's own settings when one is added "
                       "from the Manage card, so a change made to it by hand is lost then."}]})
    if note:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": note}})
    blocks += _error(error)
    if options:
        blocks.append({"type": "input", "block_id": "gc_instr_pick", "label": {"type": "plain_text", "text": "Part"},
                       "element": {"type": "static_select", "action_id": "gc_instr_pick_select",
                                   "placeholder": {"type": "plain_text", "text": "Pick a part to edit"},
                                   "options": options}})
    blocks.append({"type": "actions", "elements": (
        ([_submit(ACTION_INSTR_EDIT, key, "Edit this part")] if options else [])
        + [_plain_button(ACTION_INSTR_ADD, key, "Add something new"),
           _plain_button(ACTION_INSTR_SYNC, key, "Update skills & knowledge"),
           _plain_button(ACTION_INSTR_FILE, key, "Download full text"),
           _plain_button(ACTION_MANAGE_DONE, key, "Back")])})
    return blocks


def instr_sync_blocks(key, notes, preview):
    """What "Update skills & knowledge" would do, and the skills part as it would read."""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Apply this change?*  Skills & knowledge"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join("\u2022 " + n for n in notes)}},
        *([{"type": "section", "text": {"type": "mrkdwn", "text": "*The skills part would read*\n```{}```".format(_text(_unfence(preview), 1500))}}]
          if preview else []),
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "It is written to the genie in Workato and takes effect on the next question. Nothing else in the instructions changes, and "
         "you can put it back right after with *Restore previous*."}]},
        {"type": "actions", "elements": [_submit(ACTION_INSTR_APPLY, key, "Apply"), _plain_button(ACTION_INSTR, key, "Cancel")]},
    ]


def instr_add_form_blocks(key, text="", error=""):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Add something to the job instructions*"}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "For anything that fits none of the parts. Write it as the genie should read it. Next you see where it would go "
         "(a part it reads like, or a new section named from it), and can change that before anything is saved."}]},
        *_error(error),
        _text_input("gc_instr_new", "What should the genie know or do?", "For example: when someone asks about a table, name the base",
                    text, multiline=True, max_length=INSTR_TEXT_MAX),
        {"type": "actions", "elements": [_submit(ACTION_INSTR_ADD_SAVE, key, "Continue"),
                                         _plain_button(ACTION_INSTR, key, "Back to the parts")]},
    ]


def instr_place_blocks(key, segments, placement, text, error=""):
    """Where the new text would go: the suggestion is pre-selected, every part's end and "a new section" can be chosen."""
    targets = section_targets(segments)[:INSTR_PICK_MAX - 1]
    options = [_option("Add to: " + title, str(number)) for number, title, _kind in targets] + [_option("A new section", "new")]
    initial = next((o for o in options if o["value"] == (str(placement["unit"]) if placement["mode"] == "append" else "new")), options[-1])
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Where should this go?*"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "```{}```".format(_text(_unfence(text), 900))}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": placement["reason"]}]},
        *_error(error),
        {"type": "input", "block_id": "gc_instr_where", "label": {"type": "plain_text", "text": "Place"},
         "element": {"type": "static_select", "action_id": "gc_instr_where_select", "options": options, "initial_option": initial}},
        _text_input("gc_instr_heading", "Name of the new section", "Only used for a new section", placement["heading"], optional=True),
        {"type": "actions", "elements": [_submit(ACTION_INSTR_PLACE, key, "Show the change"),
                                         _plain_button(ACTION_INSTR_ADD, key, "Back")]},
    ]


def instr_form_blocks(key, number, label, text, text_digest, error=""):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Edit: {}*".format(_text(label, 120))}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "Only this part changes, up to {:,} characters. You will see the change before it is saved.".format(INSTR_TEXT_MAX)}]},
        *_error(error),
        _text_input("gc_instr_text", "Text", "What the genie should do or know here", text, multiline=True,
                    max_length=INSTR_TEXT_MAX),
        {"type": "actions", "elements": [
            _submit(ACTION_INSTR_SAVE, "{}|{}|{}".format(key, number, text_digest), "Save"),
            _plain_button(ACTION_INSTR, key, "Back to the parts")]},
    ]


def _unfence(text):
    """The text with any triple backtick turned into quotes, so it can sit inside a code block."""
    return text.replace("`" * 3, "'" * 3)


def _line_change(old, new):
    """"+3 lines, -1 line" between two texts."""
    before, after = old.splitlines(), new.splitlines()
    added = len([l for l in after if l not in before])
    removed = len([l for l in before if l not in after])
    plural = lambda n: "{} line{}".format(n, "" if n == 1 else "s")
    return "+{}, -{}".format(plural(added), plural(removed))


def instr_confirm_blocks(key, label, old, new):
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Apply this change?*  {}".format(_text(label, 100))}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "*Now*\n```{}```".format(_text(_unfence(old), 1200))}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "*New*\n```{}```".format(_text(_unfence(new), 1200))}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text":
         "{} · it is written to the genie in Workato and takes effect on the next question. The text as it is now is kept, so "
         "you can put it back right after.".format(_line_change(old, new))}]},
        {"type": "actions", "elements": [_submit(ACTION_INSTR_APPLY, key, "Apply"),
                                         _plain_button(ACTION_INSTR, key, "Cancel")]},
    ]


# --------------------------------------------------------------------------
# Reading a click
# --------------------------------------------------------------------------

def _load_list(value):
    if isinstance(value, list):
        return value
    try:
        loaded = json.loads(value or "[]")
    except ValueError:
        return []
    return loaded if isinstance(loaded, list) else []


def ruby_hash_to_json(text):
    """A Workato object pill mapped into a text field arrives as a Ruby hash
    ({"a"=>1, "b"=>nil}), not JSON. Outside string literals, => becomes : and
    nil becomes null; string contents are left exactly as they are."""
    out, i, in_string = [], 0, False
    while i < len(text):
        char = text[i]
        if in_string:
            out.append(char)
            if char == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 1
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
            out.append(char)
        elif text.startswith("=>", i):
            out.append(":")
            i += 1
        elif text.startswith("nil", i) and not text[i - 1:i].isalnum() \
                and not text[i + 3:i + 4].isalnum():
            out.append("null")
            i += 2
        else:
            out.append(char)
        i += 1
    return "".join(out)


def parse_payload(raw, warnings, field="payload_json"):
    """The Slack payload (or any object input, named by `field`) as a dict, whether
    it came as a dict, JSON or a Ruby hash."""
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    if not text:
        return {}
    for candidate in (text, ruby_hash_to_json(text)):
        try:
            payload = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(payload, dict):
            return payload
    warnings.append("{} could not be parsed; map it with .to_json".format(field))
    return {}


def read_click(input, warnings):
    """Everything a click carries, from the raw Slack payload when there is one,
    with the recipe's own fields as fallback.

    The payload's action_id wins over the `action` input: a payload means this
    is a click, whatever `action` was left set to in the recipe."""
    payload = parse_payload(input.get("payload_json"), warnings)
    actions = payload.get("actions") or [{}]
    container = payload.get("container") or {}
    message = payload.get("message") or {}
    # A button value is "<draft key>" or "<draft key>|<page>" on the projects step,
    # "<draft key>|<persona>" on a persona card.
    value = actions[0].get("value") or input.get("action_value") or ""
    key, _, page = value.partition("|")
    return {
        "action_id": (actions[0].get("action_id") or input.get("action")
                      or input.get("action_id") or ""),
        "key": key,
        "page": int(page) if page.isdigit() else 0,
        "arg": page,                               # whatever follows the key, as text
        "state": (payload.get("state") or {}).get("values") or {},
        "blocks": message.get("blocks") or [],     # the clicked message, as Slack has it
        "user_id": (payload.get("user") or {}).get("id") or input.get("user_id") or "",
        "channel": ((payload.get("channel") or {}).get("id") or container.get("channel_id")
                    or input.get("channel") or ""),
        "message_ts": (container.get("message_ts") or message.get("ts")
                       or input.get("message_ts") or ""),
        "thread_ts": (container.get("thread_ts") or message.get("thread_ts")
                      or input.get("thread_ts") or input.get("message_ts") or ""),
    }


def _state(state, block_id, action_id):
    return (state.get(block_id) or {}).get(action_id) or {}


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def check_keyword(raw):
    value = (raw or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{3,15}", value):
        return None, "Keyword must be one word, 3-15 letters or digits."
    if value in RESERVED_KEYWORDS:
        return None, "`{}` is too common and would fire on normal chat.".format(value)
    return value, None


def check_name(raw):
    value = " ".join((raw or "").split())
    if not 3 <= len(value) <= 60:
        return None, "Genie name must be 3-60 characters."
    return value, None


def check_purpose(raw):
    value = (raw or "").strip()
    if len(value) < PURPOSE_MIN:
        return None, ("Tell Integra what the genie should do in a sentence or two "
                      "(at least {} characters).".format(PURPOSE_MIN))
    return value[:PURPOSE_MAX], None


def parse_emails(raw):
    """The email addresses in `raw`, lowercased and without repeats. Commas, semicolons, spaces
    and new lines all separate them, so "a@x.com, B@x.com;c@x.com" is three."""
    found = []
    for item in re.split(r"[,;\s]+", str(raw or "")):
        item = item.strip().strip("<>").lower()
        if item.startswith("mailto:"):
            item = item[7:]
        if "@" in item and item not in found:
            found.append(item)
    return found


NOT_AUTHORIZED = ("Sorry, I can't set up a genie for you: this is limited to a small group of "
                  "people. If you think you should have access, please ask the owners of the "
                  "Genie Console to add you.")


def _link(url, text):
    """A Slack link that shows only `text` (escaped: & < > | would break it)."""
    text = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") \
        .replace("|", "/")
    return "<{}|{}>".format(url, text) if url else text


def kb_link(kb):
    """The knowledge base's name, linked to its page."""
    return _link(KB_PAGE_URL.format(kb["id"]) if kb.get("id") else "",
                 kb.get("name") or kb.get("id") or "")


def genie_link(row):
    """The genie's name, linked to its page (plain name before the genie exists)."""
    return _link(GENIE_URL.format(row["id"]) if row.get("id") else "", row.get("genie_name") or "")


def project_links(projects, limit=6):
    """Project names, each linked to its folder's assets page in Workato."""
    projects = _load_list(projects)
    names = ", ".join(_link(PROJECT_URL.format(p["folder_id"]) if p.get("folder_id") else "",
                            p.get("name") or str(p.get("id"))) for p in projects[:limit])
    more = len(projects) - limit
    return (names + (" and {} more".format(more) if more > 0 else "")) or "none"


def check_kb_name(raw):
    value = " ".join((raw or "").split())
    if not 3 <= len(value) <= 60:
        return None, "Knowledge base name must be 3-60 characters."
    return value, None


def check_kb_description(raw):
    value = (raw or "").strip()
    if len(value) < KB_DESCRIPTION_MIN:
        return None, ("Describe what the knowledge base holds in a sentence or two (at least "
                      "{} characters).".format(KB_DESCRIPTION_MIN))
    return value[:KB_DESCRIPTION_MAX], None


def check_kb_when(raw):
    value = (raw or "").strip()
    if len(value) < KB_WHEN_MIN:
        return None, ("Say when the genie should look in the knowledge base, in a sentence "
                      "(at least {} characters).".format(KB_WHEN_MIN))
    return value[:KB_WHEN_MAX], None


def kb_description(about, when):
    """What Workato keeps as the knowledge base's description: what it holds, then
    when the genie should use it."""
    return "{}\n\nUse this knowledge base when: {}".format(about, when)


KB_SECTION_START = "<!-- genie-console:knowledge-base -->"
KB_SECTION_END = "<!-- /genie-console:knowledge-base -->"
KB_INSTRUCTIONS_MODES = ("on", "off")
KB_INSTRUCTIONS_DEFAULT = "on"


def kb_instructions_mode(value):
    """"on" or "off": the `kb_instructions` input, blank = KB_INSTRUCTIONS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in KB_INSTRUCTIONS_MODES else KB_INSTRUCTIONS_DEFAULT


def kb_instructions_section(kb):
    """The part of a genie's instructions that tells it to use its knowledge base. Without it a
    genie looks in a knowledge base only when asked: its instructions are all about its skills."""
    one_line = lambda value: " ".join(str(value or "").replace("<", " ").replace(">", " ").split())
    held = one_line(kb.get("about")) or "reference material for this genie"
    return "\n".join([
        KB_SECTION_START,
        "# Your knowledge base: check it first",
        "",
        "You have a knowledge base, *{}*. It holds: {}. Use it when: {}.".format(
            one_line(kb.get("name")) or "your knowledge base", held.rstrip("."),
            one_line(kb.get("use_when")).rstrip(".") or "a question could be covered by what it holds"),
        "",
        "- Look in it before you answer, on every question it could cover, and whenever you are "
        "unsure. Never wait to be asked.",
        "- Do this alongside your skills, not instead of them: look records up with your skills, "
        "and check the knowledge base for rules, procedures and background.",
        "- Say when something you tell them comes from your knowledge base. If it has nothing on "
        "the question, carry on as usual.",
        "- Its rules about who to answer and how are yours to follow.",
        KB_SECTION_END])


# 2026-12-09, the user's ask: change a genie's instructions (its long "job description" in Workato) from Slack. The text is
# read live from Workato each time and cut into parts: every "# heading" section, and a long section into pieces of
# at most INSTR_PART_MAX characters (a Slack text box holds 3,000). The knowledge-base block, the build marker and
# whitespace between them are kept as they are and cannot be edited. join_instructions(split_instructions(t)) == t for
# any text, so nothing outside the part being edited ever changes. `edit_instructions` = on | off, blank = on.
# The knowledge-base section (between its two marker comments) is a part like the others; only the marker comments and
# the build marker are locked, so the console can still find the section to rewrite when a knowledge base is added.
EDIT_INSTRUCTIONS_MODES = ("on", "off")
EDIT_INSTRUCTIONS_DEFAULT = "on"
MANAGE_INSTRUCTIONS = EDIT_INSTRUCTIONS_DEFAULT == "on"      # main() sets it from the input at the start of every call
INSTR_PART_MAX = 2800
INSTR_TEXT_MAX = 3000
INSTR_PICK_MAX = 100
INSTR_BUILD_MARKER = re.compile(r"<!--\s*genie-console:build[^>]*-->")


def edit_instructions_mode(value):
    """"on" or "off": the `edit_instructions` input, blank = EDIT_INSTRUCTIONS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in EDIT_INSTRUCTIONS_MODES else EDIT_INSTRUCTIONS_DEFAULT


def _instr_locked(text):
    """Character ranges that are never edited: the console's marker comments (the two that frame the knowledge-base
    section and the build marker). The knowledge-base section between its markers is a part like any other."""
    ranges = []
    for marker in (KB_SECTION_START, KB_SECTION_END):
        at = text.find(marker)
        if at != -1:
            ranges.append((at, at + len(marker)))
    for found in INSTR_BUILD_MARKER.finditer(text):
        if not any(a <= found.start() < b for a, b in ranges):
            ranges.append((found.start(), found.end()))
    return sorted(ranges)


def _instr_headings(text):
    """Offsets of the "# heading" lines (levels 1-3, at the start of a line), not counting any in a code fence."""
    starts, offset, fenced = [], 0, False
    for line in text.splitlines(True):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and re.match(r"#{1,3}[ \t]+\S", line):
            starts.append(offset)
        offset += len(line)
    return starts


def _pieces(text, limit, seps=(r"\n\s*\n", r"\n", r"[ \t]+")):
    """[(separator before, piece)]: the text cut at blank lines, then line ends, then spaces, then anywhere, so
    that every piece is at most `limit` characters. Concatenating separator + piece for all of them gives the text back."""
    if len(text) <= limit:
        return [("", text)]
    items, rest = None, ()
    for number, sep in enumerate(seps):
        parts = re.split("(" + sep + ")", text)
        if len(parts) > 1:
            items = [("", parts[0])] + [(parts[i], parts[i + 1]) for i in range(1, len(parts) - 1, 2)]
            rest = seps[number + 1:]
            break
    if items is None:
        return [("", text[i:i + limit]) for i in range(0, len(text), limit)]
    flat = []
    for sep, part in items:
        if len(part) > limit:
            inner = _pieces(part, limit, rest)
            flat.append((sep, inner[0][1]))
            flat.extend(inner[1:])
        else:
            flat.append((sep, part))
    out, lead, current, started = [], "", "", False
    for sep, part in flat:
        if started and len(current) + len(sep) + len(part) > limit:
            out.append((lead, current))
            lead, current = sep, part
        elif started:
            current += sep + part
        else:
            lead, current, started = sep, part, True
    out.append((lead, current))
    return out


def _seg(kind, head="", lead="", text="", trail="", title="", part=1, parts=1):
    return {"kind": kind, "head": head, "lead": lead, "text": text, "trail": trail,
            "title": title, "part": part, "parts": parts}


def _free_segments(free):
    """The segments of a stretch of text with no locked part in it."""
    if not free:
        return []
    starts = _instr_headings(free)
    cuts = ([0] if not starts or starts[0] > 0 else []) + starts
    segments = []
    for number, begin in enumerate(cuts):
        chunk = free[begin:cuts[number + 1] if number + 1 < len(cuts) else len(free)]
        if begin in starts:
            cut = chunk.find("\n")
            head, body = (chunk[:cut], chunk[cut:]) if cut != -1 else (chunk, "")
            title = re.sub(r"^#+[ \t]*", "", head).strip()
        elif not chunk.strip():
            segments.append(_seg("keep", text=chunk))
            continue
        else:
            head, body, title = "", chunk, "Opening text"
        core = body.strip()
        if not core:
            segments.append(_seg("edit", head=head, lead=body, title=title))
            continue
        lead, trail = body[:len(body) - len(body.lstrip())], body[len(body.rstrip()):]
        pieces = _pieces(core, INSTR_PART_MAX)
        for index, (sep, piece) in enumerate(pieces):
            segments.append(_seg("edit", head=head if index == 0 else "", lead=lead if index == 0 else sep,
                                 text=piece, trail=trail if index == len(pieces) - 1 else "", title=title,
                                 part=index + 1, parts=len(pieces)))
    return segments


def split_instructions(text):
    """The instructions as a list of segments; join_instructions puts them back together exactly."""
    text = str(text or "")
    segments, position = [], 0
    for begin, end in _instr_locked(text):
        segments += _free_segments(text[position:begin])
        segments.append(_seg("keep", text=text[begin:end]))
        position = end
    return segments + _free_segments(text[position:])


def join_instructions(segments):
    return "".join(s["head"] + s["lead"] + s["text"] + s["trail"] for s in segments)


def edit_units(segments):
    """[(index in segments, label)] of the parts a person can pick, in order."""
    units = []
    for index, seg in enumerate(segments):
        if seg["kind"] == "edit":
            label = "{}. {}".format(len(units) + 1, seg["title"] or "Untitled")
            if seg["parts"] > 1:
                label += " (part {} of {})".format(seg["part"], seg["parts"])
            units.append((index, label))
    return units


def text_hash(text):
    import hashlib
    return hashlib.sha1(str(text).encode("utf-8")).hexdigest()[:8]


def with_segment_text(segments, index, new_text):
    """The instructions with the text of one segment replaced and nothing else touched."""
    changed = [dict(s) for s in segments]
    changed[index]["text"] = new_text
    return join_instructions(changed)


# Something that fits no part of the instructions: it is added to the part it reads like, or becomes a section of its own.
# Rule based (no AI): each kind of part the genie template has is recognised by its title and by the words such a part is
# written with; a text that matches none well enough starts a new section, named from what was typed. The person sees the
# suggestion and can pick another part or rename the section before anything is written.
PLACE_KINDS = (
    # kind, regex of the part's title, regex of the words a text for that part uses, hits needed
    ("avoid", r"avoid|never|don.?t", r"\b(never|don'?t|do not|avoid|must not|mustn'?t|should not|shouldn'?t|stop|no longer|refuse|"
                                      r"not allowed|forbidden)\b", 1),
    ("kb", r"knowledge base", r"\b(knowledge base|runbook|playbook|faq|documents?|docs|policy|policies|handbook|guidelines?)\b", 1),
    ("skills", r"skills?|tools?", r"\b(skills?|tools?|look ?up|invoke|fetch(es)?|search(es)? (the|in))\b", 1),
    ("track", r"track|results?|metrics?", r"\b(track|metrics?|kpis?|measure|statistics|stats|how many)\b", 1),
    ("talk", r"talk|tone|speak|style", r"\b(tone|style|friendly|formal|polite|casual|concise|brief|short(er)?|wording|emojis?|bold|"
                                        r"bullets?|bulleted|format(ting)?|language|greet(ing)?|sentences?|reply in|"
                                        r"answer in|respond in|jargon)\b", 1),
    ("who", r"who will|who", r"\b(audience|users?|teams?|people (who|asking)|stakeholders?|customers?|analysts?|developers?)\b", 2),
    ("job", r"my job|role|purpose|mission", r"\b(your (job|role|purpose|mission)|you are (a|an|the)|responsible for|you act as)\b", 1),
    ("know", r"know about|projects?", r"\b(syncs?|synchroni[sz]es?|is stored|are stored|maps? to|mapped|fields?|recipes?|flows?|"
                                       r"objects?|systems?|integrations?|webhooks?|triggers?)\b", 2),
    ("how", r"get things done|how do i|process|steps", r"\b(first|then|before (you )?answer(ing)?|steps?|process|workflow|"
                                                          r"when (someone|a user|they) asks?|always check|verify|double[- ]check)\b", 2),
)
PLACE_WEIGHT = {"avoid": 3, "kb": 3, "skills": 3, "track": 3, "job": 3, "talk": 2, "who": 1, "know": 1, "how": 1}   # how telling a hit is
PLACE_STOP = set("the a an and or to of in on for with is are be this that it as at by from you your should must always never "
                 "please also when if then them they their there have has had can will not but any all".split())
HEADING_FILLERS = re.compile(
    r"^(?:please|always|never|also|and|remember to|make sure(?: that)?|you (?:should|must|need to|have to|can)|"
    r"(?:when|whenever|if)\s+(?:(?:someone|somebody|a user|users?|they|people|anyone|the user)\s+(?:asks?|wants?|mentions?)|asked|asking)"
    r"(?:\s+(?:about|for|to))?|for questions (?:about|on)|questions about|regarding|about|our|the|an?|my|your)\b[\s,:]*", re.I)
HEADING_STOP_END = {"a", "an", "the", "of", "in", "on", "for", "to", "and", "or", "with", "is", "are", "at", "by"}


def section_kind(title):
    """Which kind of part of the genie template a part's title is: avoid, kb, skills, track, talk, who, job, know, how; or None."""
    for kind, title_pattern, _words, _need in PLACE_KINDS:
        if re.search(title_pattern, str(title or ""), re.I):
            return kind
    return None


def section_targets(segments):
    """[(unit number of the section's last part, title, kind)]: where a text can be added (the end of each section)."""
    out = []
    for number, (index, _label) in enumerate(edit_units(segments)):
        seg = segments[index]
        if seg["part"] == seg["parts"]:
            out.append((number, seg["title"] or "Untitled", section_kind(seg["title"])))
    return out


def suggest_heading(text):
    """A short name for a new section, from what was typed: its topic, without the filler a rule starts with."""
    first = re.split(r"(?<=[.!?])\s|\n", str(text or "").strip())[0]
    first = re.sub(r"^[\-*•\d.)\s]+", "", first)
    for _ in range(4):
        trimmed = HEADING_FILLERS.sub("", first)
        if trimmed == first:
            break
        first = trimmed
    clause = re.split(r"[,;:.!?()]", first)[0]
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'/&-]*", clause)[:6]
    while words and words[-1].lower() in HEADING_STOP_END:
        words.pop()
    heading = " ".join(words)
    if len(heading) < 3:
        return "Extra guidance"
    return heading[:1].upper() + heading[1:]


def check_heading(raw, segments):
    """(heading, error) for the name typed for a new section."""
    heading = " ".join(str(raw or "").lstrip("# ").split())
    if not 3 <= len(heading) <= 60:
        return None, "A section name is 3 to 60 characters."
    if "genie-console:" in heading:
        return None, "Take `genie-console:` out of the name."
    if any(heading.lower() == str(seg["title"]).strip().lower() for seg in segments if seg["kind"] == "edit"):
        return None, "There is already a part called *{}*: choose *Add to* it instead, or name the new one differently.".format(heading)
    return heading, None


def suggest_placement(segments, text):
    """{mode: "append" | "new", unit, title, heading, reason}: the part this text reads like (the end of it), else a new
    section with a name made from the text."""
    targets = section_targets(segments)
    lowered = str(text or "").lower()
    best = None                                          # (score, unit number, title, words it matched)
    for number, title, kind in targets:
        rule = next((r for r in PLACE_KINDS if r[0] == kind), None)
        if not rule:
            continue
        found = re.findall(rule[2], lowered)
        score = len(found) * PLACE_WEIGHT.get(kind, 1)
        if len(found) >= rule[3] and (best is None or score > best[0]):
            hits = [f if isinstance(f, str) else next((g for g in f if g), "") for f in found]
            best = (score, number, title, [h for h in hits if h][:3])
    # a part the template does not have (a section someone added): by the words it already uses
    mine = {w for w in re.findall(r"[a-z0-9]{4,}", lowered) if w not in PLACE_STOP}
    units = edit_units(segments)
    for number, title, kind in targets:
        if kind is not None or not mine:
            continue
        body = " ".join(segments[i]["text"].lower() for i, _l in units if segments[i]["title"] == title)
        shared = mine & {w for w in re.findall(r"[a-z0-9]{4,}", body) if w not in PLACE_STOP}
        score = 2 * len(shared)
        if len(shared) >= 3 and len(shared) >= 0.4 * len(mine) and (best is None or score > best[0]):
            best = (score, number, title, sorted(shared)[:3])
    heading = suggest_heading(text)
    if best:
        return {"mode": "append", "unit": best[1], "title": best[2], "heading": heading,
                "reason": "It reads like *{}* (it mentions {}).".format(best[2], ", ".join("`{}`".format(h) for h in best[3]))}
    return {"mode": "new", "unit": None, "title": "", "heading": heading,
            "reason": "It does not read like any part that is there, so it would start a new section."}


def append_to_part(old, text):
    """The part's text with the new text after it: on the next line when both are bullet lists, else after a blank line."""
    old, text = str(old or "").rstrip(), str(text or "").strip()
    if not old:
        return text
    last = old.splitlines()[-1].lstrip()
    bullet = lambda line: line.lstrip().startswith(("- ", "* ", "• "))
    both = last.startswith(("- ", "* ", "• ")) and all(bullet(l) for l in text.splitlines() if l.strip())
    return old + ("\n" if both else "\n\n") + text


def insert_section_text(full, segments, heading, text):
    """(the instructions with a new section in them, the exact text inserted): see insert_block."""
    return insert_block(full, segments, "# {}\n{}".format(heading, str(text).strip()))


def insert_block(full, segments, block):
    """(the instructions with `block` in them, the exact text inserted). The block goes before the knowledge-base
    section or the build marker (the console's tail), else at the end. Nothing else changes, so removing the inserted text
    puts the instructions back exactly."""
    cut = len(full)
    position = 0
    for seg in segments:
        raw = seg["head"] + seg["lead"] + seg["text"] + seg["trail"]
        if seg["kind"] == "keep" and (seg["text"] == KB_SECTION_START or INSTR_BUILD_MARKER.fullmatch(seg["text"] or "")):
            cut = position
            break
        position += len(raw)
    before, after = full[:cut], full[cut:]
    lead = "\n" * max(0, 2 - (len(before) - len(before.rstrip("\n")))) if before.strip() else ""
    trail = "\n" * max(0, 2 - (len(after) - len(after.lstrip("\n")))) if after.strip() else ""
    inserted = lead + block + trail
    return before + inserted + after, inserted


# Skills and the knowledge base as parts of their own, built from what is really attached to the genie (2026-12-09: a genie built
# before they were sections lists its skills inside "How do I get things done?", and the list went stale: 2 of 6 skills).
# "Update skills & knowledge" reads the genie's attached skills from Workato and: adds a "What skills do I have?" part (moving
# the old inline list into it, lines a person wrote kept as written), or refreshes the part that is there (a line for a skill
# that is attached is kept as it is, missing skills are added, nothing is removed); adds the knowledge-base part when the genie has a
# knowledge base and the instructions have none.
SKILLS_TITLE = "What skills do I have?"
SKILLS_HEADER = re.compile(r"^\s*(?:your skills\b.*|you have no lookup skills\b.*)$", re.I)
SKILL_REMINDER = re.compile(r"^\s*look records up with a skill\b", re.I)
SKILL_BULLET = re.compile(r"^\s*[-*•]\s+")
SKILL_NAME = re.compile(r"^\s*[-*•]\s+\*\*(.+?)\*\*")
SKILL_REMINDER_TEXT = "Look records up with a skill; never answer from memory what a skill can tell."
SKILL_DESC_MAX = 240


def skill_display(skills_raw, genie_name):
    """[{name, full_name, handle, description}] from Workato's skill rows: the name without the "<genie> · " the console puts in
    front of its own skills, the description from the routing text ("Use when ... . Fetches ..." keeps what it fetches),
    the shared analyst skill last."""
    out = []
    prefix = norm(genie_name)
    for row in skills_raw:
        full = " ".join(str(row.get("name") or "").split())
        name = full
        if " · " in full and prefix and norm(full.split(" · ", 1)[0]) == prefix:
            name = full.split(" · ", 1)[1]
        desc = " ".join(str(row.get("trigger_description") or row.get("description") or "").split())
        parts = re.split(r"(?<=[.!?])\s+", desc, maxsplit=1)
        if len(parts) == 2 and re.match(r"(?i)use (?:this )?when\b", parts[0]):
            desc = parts[1]
        desc = _text(desc, SKILL_DESC_MAX) if desc else "Look up one record."
        if name:
            out.append({"name": name, "full_name": full, "handle": str(row.get("id") or ""), "description": desc})
    return sorted(out, key=lambda k: (k["full_name"].lower().startswith("workato ·"), k["name"].lower()))


def find_skills_block(text):
    """The inline skills list in a text: {lines, start, end, bullets, paragraph}, or None. It is a "Your skills:" line, the bullet lines
    after it, and the console's reminder paragraph ("Look records up with a skill ...") when that follows; `end` is after all of it."""
    lines = str(text or "").split("\n")
    for start, line in enumerate(lines):
        if SKILLS_HEADER.match(line):
            k = start + 1
            while k < len(lines) and SKILL_BULLET.match(lines[k]):
                k += 1
            end, paragraph = k, []
            j = k
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and SKILL_REMINDER.match(lines[j]):
                m = j
                while m < len(lines) and lines[m].strip():
                    m += 1
                paragraph, end = lines[j:m], m
            return {"lines": lines, "start": start, "end": end, "bullets": lines[start + 1:k], "paragraph": paragraph,
                    "bullets_end": k}
    return None


def without_block(block):
    """The text of the lines around a skills block, joined with one blank line where it was."""
    before = "\n".join(block["lines"][:block["start"]]).rstrip("\n")
    after = "\n".join(block["lines"][block["end"]:]).lstrip("\n")
    return before + ("\n\n" if before and after else "") + after


def merge_skill_lines(existing, skills):
    """(lines, added names, kept lines that match no attached skill): the bullet lines for the part. A line for a skill that is
    attached stays as it is written, a skill with no line gets one, a line that matches no attached skill is kept at the end."""
    named = {}
    for line in existing:
        found = SKILL_NAME.match(line)
        if found:
            named.setdefault(norm(found.group(1)), line)
    used, out, added = set(), [], []
    for skill in skills:
        key = next((k for k in (norm(skill["name"]), norm(skill["full_name"])) if k in named), None)
        if key:
            out.append(named[key])
            used.add(key)
        else:
            out.append("- **{}**: {}".format(skill["name"], skill["description"]))
            added.append(skill["name"])
    leftovers = [line for line in existing
                 if not SKILL_NAME.match(line) or norm(SKILL_NAME.match(line).group(1)) not in used]
    return out + leftovers, added, leftovers


def make_patch(old, new):
    """The line-level difference between two texts: [{at, del, add}], `at` = the line of `old` where `del` (lines) is replaced by `add`."""
    import difflib
    before, after = str(old).split("\n"), str(new).split("\n")
    return [{"at": i1, "del": before[i1:i2], "add": after[j1:j2]}
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes() if tag != "equal"]


def apply_patch(text, hunks):
    """`text` with the hunks applied, or None when a line it expects is not where it expects it (the text changed)."""
    lines = str(text).split("\n")
    for hunk in sorted(hunks, key=lambda h: -h["at"]):
        if lines[hunk["at"]:hunk["at"] + len(hunk["del"])] != hunk["del"]:
            return None
        lines[hunk["at"]:hunk["at"] + len(hunk["del"])] = hunk["add"]
    return "\n".join(lines)


def reverse_patch(hunks):
    """The hunks that undo `hunks`: placed in the text the patch produced."""
    out, delta = [], 0
    for hunk in sorted(hunks, key=lambda h: h["at"]):
        out.append({"at": hunk["at"] + delta, "del": hunk["add"], "add": hunk["del"]})
        delta += len(hunk["add"]) - len(hunk["del"])
    return out


def sync_sections(text, segments, skills, kb, genie_name=""):
    """(the new instructions, notes). Skills: a part of their own built from `skills` (see skill_display); a knowledge-base part from `kb`
    when the genie has a knowledge base and the instructions have no such part. Nothing else changes."""
    segs = [dict(seg) for seg in segments]
    notes, units = [], edit_units(segments)
    have = next((i for i, _l in units if section_kind(segs[i]["title"]) == "skills"), None)
    if have is not None:                                              # refresh the part that is there
        block = find_skills_block(segs[have]["text"])
        existing = block["bullets"] if block else []
        merged, added, leftovers = merge_skill_lines(existing, skills)
        if block and merged != existing:
            segs[have]["text"] = "\n".join(block["lines"][:block["start"] + 1] + merged + block["lines"][block["bullets_end"]:])
        elif not block and merged:
            segs[have]["text"] = "Your skills:\n" + "\n".join(merged) + ("\n\n" + segs[have]["text"] if segs[have]["text"].strip() else "")
        notes.append("Skills part: {}{}{}.".format(
            "{} added".format(len(added)) if added else "already lists every attached skill",
            " (" + ", ".join(added[:6]) + (", ..." if len(added) > 6 else "") + ")" if added else "",
            "; {} line{} kept that match no attached skill".format(len(leftovers), "" if len(leftovers) == 1 else "s") if leftovers else ""))
        joined = join_instructions(segs)
    else:                                                             # a skills part of its own, from the old inline list
        holder = next((i for i, _l in units if find_skills_block(segs[i]["text"])), None)
        block = find_skills_block(segs[holder]["text"]) if holder is not None else None
        merged, added, leftovers = merge_skill_lines(block["bullets"] if block else [], skills)
        if block:
            segs[holder]["text"] = without_block(block)
            target = max(i for i, _l in units if segs[i]["title"] == segs[holder]["title"])
        else:
            how = [i for i, _l in units if section_kind(segs[i]["title"]) == "how"]
            target = max(how) if how else None
        body = ["Your skills:" if merged else "You have no lookup skills: answer from what you know and say so."] + merged
        body += ["", "\n".join(block["paragraph"]) if block and block["paragraph"] else SKILL_REMINDER_TEXT]
        section = "# {}\n{}".format(SKILLS_TITLE, "\n".join(body))
        if target is not None:
            segs[target]["text"] = (segs[target]["text"].rstrip("\n") + "\n\n" if segs[target]["text"].strip() else "") + section
            joined = join_instructions(segs)
        else:
            joined = insert_block(join_instructions(segs), segs, section)[0]
        notes.append("Skills part added with {} skill{}{}.".format(
            len(merged), "" if len(merged) == 1 else "s",
            "; the old list in *{}* moved into it".format(segments[holder]["title"]) if block else ""))
        if leftovers:
            notes.append("{} line{} of the old list match no attached skill and were kept: check them.".format(len(leftovers), "" if len(leftovers) == 1 else "s"))
    if kb and kb.get("id") and KB_SECTION_START not in joined:
        joined = insert_block(joined, split_instructions(joined), kb_instructions_section(kb))[0]
        notes.append("Knowledge-base part added for *{}*.".format(_text(kb.get("name") or kb.get("id"), 60)))
    elif kb and kb.get("id"):
        notes.append("The knowledge-base part is already there.")
    else:
        notes.append("No knowledge base is attached to this genie, so there is no knowledge-base part. *Add knowledge base* on the Manage card adds one with its part.")
    return joined, notes


def check_instruction_text(raw):
    """(text, error) for what was typed into a section's box."""
    text = str(raw or "").replace("\r\n", "\n").strip()
    if not text:
        return None, "The text can't be empty. Write `None.` if this part should say nothing."
    if len(text) > INSTR_TEXT_MAX:
        return None, "That is {:,} characters: a part holds at most {:,}.".format(len(text), INSTR_TEXT_MAX)
    if "genie-console:" in text:
        return None, "The knowledge-base block and the build marker are kept by the console: take `genie-console:` lines out of the text."
    return text, None


def with_kb_section(instructions, kb):
    """The instructions with the knowledge-base section in them: put in place of the one already
    there (found by its markers), or added at the end. Running it twice changes nothing more."""
    section, text = kb_instructions_section(kb), str(instructions or "")
    start, end = text.find(KB_SECTION_START), text.find(KB_SECTION_END)
    if start != -1 and end > start:
        return text[:start] + section + text[end + len(KB_SECTION_END):]
    return (text.rstrip() + "\n\n" if text.strip() else "") + section


def _split(value):
    """A comma-separated string, or a list, as a list of stripped strings."""
    items = value if isinstance(value, list) else str(value if value is not None else "").split(",")
    return [str(item).strip() for item in items]


def parse_kb_docs(raw, warnings):
    """The documents on offer, [{file_name, file_id}], from the kb_doc_detail input:
    {"file_name": "Doc A,Doc B", "file_id": "id1,id2"}, the names and the IDs each
    comma-separated, in the same order. [] when there are none, or -- with a warning --
    when the two lists don't line up: guessing which name goes with which ID could put
    the wrong document in the knowledge base."""
    detail = parse_payload(raw, warnings, "kb_doc_detail")
    names, ids = _split(detail.get("file_name")), _split(detail.get("file_id"))
    if not any(ids):
        return []
    if not any(names):
        names = [""] * len(ids)                 # no names given: the IDs label the options
    if len(names) != len(ids):
        warnings.append("kb_doc_detail: {} names but {} ids (a name with a comma in it?): "
                        "no documents offered".format(len(names), len(ids)))
        return []
    docs, seen = [], set()
    for name, file_id in zip(names, ids):
        if not file_id or file_id in seen:
            continue
        if len(file_id) > SLACK_OPTION_TEXT:    # an option's value is 75 characters at most
            warnings.append("kb_doc_detail: the id of '{}' is over {} characters: left out"
                            .format(_text(name, 40), SLACK_OPTION_TEXT))
            continue
        seen.add(file_id)
        docs.append({"file_name": name or file_id, "file_id": file_id})
    if len(docs) > KB_DOCS_MAX:
        warnings.append("kb_doc_detail: {} documents, but one Slack select holds {}: the rest "
                        "are not offered".format(len(docs), KB_DOCS_MAX))
    return docs[:KB_DOCS_MAX]


# --------------------------------------------------------------------------
# Integra: the genie that builds genies
# --------------------------------------------------------------------------

# How skills are named. Integra used to name them after the question a person might ask ("Diagnose
# why a Salesforce Quote did not sync to a NetSuite Sales Order"), which made long lists of
# overlapping skills. A skill is one simple lookup; the genie itself puts several lookups together to
# diagnose something. The `skill_naming` input = simple | old, blank = simple; old sends the task
# without the note (the names are then Integra's own, as before).
SKILL_NAMING_MODES = ("simple", "old")
SKILL_NAMING_DEFAULT = "simple"
SKILL_NAMING_NOTE = (
    "Keep every skill small and simple: ONE lookup of ONE kind of record in ONE system. Name it "
    "'<Verb> <record> from <System>' in 2 to 6 words, for example 'Get account from Salesforce', "
    "'Get quote from Salesforce', 'Get contact from NetSuite', 'Get invoice from NetSuite', "
    "'Get recent jobs of a recipe'. Use Get / Find / List / Search / Check as the verb. Never name a "
    "skill after a question or an investigation: no 'Diagnose why...', 'Find out why...', "
    "'Investigate...', 'Troubleshoot...' and no '...did not sync to...'. Two systems in one name is "
    "a sign it should be two skills. Do not plan a skill for a combination of lookups or for "
    "diagnosing a sync: the genie works that out by calling the simple lookups one after the other. "
    "The description is one plain sentence saying what it fetches and what it needs as input.")


CONNECTIONS_NOTE = ("Use exactly these connections: for every app listed in connections, select the "
                    "connection with that id for the skill's steps (recipe_builder_select_connections). "
                    "Do not pick another one for that app, even if you find others. For an app that is "
                    "not listed, choose a connection the project's recipes already use, as before. Never "
                    "create a connection.")


def skill_naming_mode(value):
    """"simple" or "old": the `skill_naming` input, blank = SKILL_NAMING_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_NAMING_MODES else SKILL_NAMING_DEFAULT


# Which fields a skill returns. Integra used to be told to return "the fields a person would ask
# about" and nothing more, so it guessed a short list and left out things the recipes do carry (a
# customer's name next to its id). A field that is not in the skill's result can never reach the
# genie, however much the lookup step returns. The `skill_fields` input = all | old, blank = all;
# old sends the task without the notes (Integra then follows its own instructions, as before).
SKILL_FIELDS_MODES = ("all", "old")
SKILL_FIELDS_DEFAULT = "all"
SKILL_FIELDS_PLAN_NOTE = (
    "This replaces the rule that `returns` holds only the fields a person would ask about. For each "
    "skill, `returns` lists EVERY field of that record that any recipe of the projects reads, maps, "
    "filters on or writes, in either direction (the system the recipe reads from and the one it writes "
    "to), plus the record's own identifiers and its status. When a field holds a reference to another "
    "record (a customer, account, owner, item, subsidiary), list its readable counterpart as well as "
    "its id: the customer's name next to the customer id, never the id alone. Take the names from the "
    "recipes' field mappings and from the lookup action's own output, never from memory. To keep an "
    "entry short, give each returned field as its name only, and add a description only where the "
    "name is not obvious. Up to 40 fields per skill. Leave a field out only when you cannot read it, "
    "and say so in `notes`.")
SKILL_FIELDS_BUILD_NOTE = (
    "This replaces the rule that the result holds only the fields in `returns` and nothing more. "
    "The skill returns EVERY field in `returns` (the plan lists every field the project's recipes "
    "use for this record), one result field each, in result_schema_json and in "
    "workflow_return_result. Do not build one JSON string of the whole record and do not use the "
    "lookup step itself as a datapill: map each field separately. Call "
    "recipe_builder_get_datapills for the lookup step and map each returned field to the datapill "
    "it lists for it, never a path typed by hand. Return a reference as two fields, its id and its "
    "readable name (the customer's name next to the customer id). A list the lookup returns (such "
    "as line items or applied invoices) may be returned as one field by mapping its own list datapill "
    "through to_json. If a field in `returns` has no datapill in the lookup's output, leave it "
    "out and say so in `summary`. A field that is empty for a record is still returned (empty). "
    "Never return a credential, password, token or key field. Before recipe_builder_push, check "
    "that the recipe reports no invalid datapill; a skill that cannot be saved is worse than one "
    "missing a field, so remove the field that is invalid and push again.")


def skill_fields_mode(value):
    """"all" or "old": the `skill_fields` input, blank = SKILL_FIELDS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_FIELDS_MODES else SKILL_FIELDS_DEFAULT


# The plan job needs what the project's recipes read and write. Integra used to read them itself with recipe_get,
# but one recipe is often 500 KB to 1 MB of JSON (every field's schema and ID), so Integra's runtime saved the
# answer to a file it has no tool to open, and the plan failed ("could not read the project recipes"). The console
# can read them by API and hand Integra a short digest: first every field the recipes select or use, by system
# and object (the union over all recipes, so a skill's `returns` can be taken straight from it), then per recipe
# each step's app, action and object, what it maps (field=<where it comes from>) and its conditions. Nothing is
# typed per connector: it reads the recipe's own structure. The `plan_digest` input = on | off, blank = off.
PLAN_DIGEST_MODES = ("on", "off")
PLAN_DIGEST_DEFAULT = "off"
DIGEST_FIELDS_TOTAL = 14000     # characters for the field section
DIGEST_RECIPES_TOTAL = 24000    # characters for the per-recipe lines
DIGEST_PER_RECIPE = 2200
DIGEST_LINE = 180
DIGEST_NOT_APPS = {"catch", "foreach", "repeat", "while_condition", "workato_recipe_function", "workato", "clock", "",
                   "workato_app", "workato_smart_list", "workato_variable", "workato_skill", "lookup_table", "logger"}
DIGEST_NOT_FIELDS = {"limit", "flow_id", "batch_size", "table_list", "field_list", "since_offset", "ns_object", "sobject_name",
                     "object", "object_name", "entity", "record_type", "table_id", "table", "resource", "Synchronous"}
DIGEST_LIST_INLINE = 8          # a selected-fields list this short stays on the step's own line
DIGEST_WORKERS = 6
DIGEST_SECONDS = 40             # the whole read; a recipe not read in time is named, not waited for
DIGEST_SKIP_KEYS = {"uuid", "extended_input_schema", "extended_output_schema", "toggleCfg", "visible_config_fields",
                    "dynamicPickListSelection", "job_report_config", "job_report_schema", "source", "filter"}
DIGEST_OBJECT_KEYS = ("sobject_name", "ns_object", "object", "object_name", "entity", "record_type", "table_id", "table", "resource")
DIGEST_NOTE = ("the recipes are read for you, in the <recipe_digest> block below this job: first the fields the "
               "recipes select or use, by system and object (use them for each skill's `returns`), then each recipe's "
               "steps (app.action), what they map (field=<where it comes from>) and their conditions. Plan from it "
               "instead of calling recipe_get: a recipe_get answer is often too big to read. Use recipe_get only for "
               "a recipe that is missing from the digest, and skip one whose answer was saved to a file. Do not guess "
               "what the digest does not show; say so in `notes`.")
PILL = re.compile(r"_dp\('(\{.*?\})'\)")


def plan_digest_mode(value):
    """"on" or "off": the `plan_digest` input, blank = PLAN_DIGEST_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in PLAN_DIGEST_MODES else PLAN_DIGEST_DEFAULT


def pill_parts(raw):
    """(provider, field) of a datapill's own JSON: ('salesforce', 'SBQQ__Account__r.Id'); a project property is
    ('property', 'cut_off_date'). The step it comes from and the [] of a list item are dropped."""
    try:
        pill = json.loads(raw)
    except ValueError:
        return "?", "?"
    if pill.get("pill_type") == "project_property":
        return "property", str(pill.get("property_name") or "?")
    path = [str(e) for e in pill.get("path") or [] if not isinstance(e, dict)]
    return str(pill.get("provider") or ""), ".".join(path) or str(pill.get("pill_type") or "?")


def digest_text(value, facts=None):
    """A recipe setting as short text: a pill becomes <provider.field> (and is noted in `facts`), a multi-line list
    a comma list, a literal stays only when short."""
    text = str(value)
    if "_dp(" in text:
        names = []
        for raw in PILL.findall(text):
            provider, field = pill_parts(raw)
            names.append("{}.{}".format(provider, field) if provider != "property" else "property:" + field)
            if facts is not None and provider not in DIGEST_NOT_APPS and provider != "property" and field != "?":
                facts["used"].setdefault(provider, set()).add(field)
        return "<" + "+".join(names[:3]) + ">" if names else ""
    if "\n" in text:
        items = [i.strip() for i in text.split("\n") if i.strip()]
        return "[" + ", ".join(items[:DIGEST_LIST_INLINE]) + (" +{} more".format(len(items) - DIGEST_LIST_INLINE)
                                                              if len(items) > DIGEST_LIST_INLINE else "") + "]"
    return text if len(text) <= 40 else text[:37] + "..."


def digest_input(value, facts, prefix="", depth=0, out=None):
    """['key=value', ...] of a step's input, one entry per setting; nested objects are flattened to depth 3."""
    out = out if out is not None else []
    if isinstance(value, dict):
        for key, inner in value.items():
            if key in DIGEST_SKIP_KEYS or depth > 3:
                continue
            name = (prefix + "." if prefix else "") + str(key)
            if isinstance(inner, (dict, list)):
                digest_input(inner, facts, name, depth + 1, out)
            elif inner not in (None, "", False):
                if looks_secret(name) or looks_secret(str(inner)[:60], squash=False):
                    out.append(name + "=(hidden)")
                else:
                    shown = digest_text(inner, facts)
                    if shown:
                        out.append(name + "=" + shown)
    elif isinstance(value, list):
        for inner in value[:20]:
            if isinstance(inner, (dict, list)):
                digest_input(inner, facts, prefix, depth + 1, out)
            elif inner not in (None, ""):
                out.append(prefix + "=" + digest_text(inner, facts))
    return out


def digest_recipe(recipe, names=None, facts=None):
    """(text, is_skill). One recipe as a few lines; `facts` ({"selected": {(app, object): set}, "used": {app: set}})
    collects the fields it selects and uses. is_skill is True for a recipe that is a genie skill (its trigger is
    workato_skill): those are not project recipes and are left out."""
    facts = facts if facts is not None else {"selected": {}, "used": {}, "set": {}}
    try:
        code = json.loads(recipe.get("code") or "{}")
    except ValueError:
        return "", False
    if str(code.get("provider") or "") == "workato_skill":
        return "", True
    lines = ["#{} {} [{}]".format(recipe.get("id"), recipe.get("name"), "running" if recipe.get("running") else "stopped")]

    def walk(node, depth):
        keyword = str(node.get("keyword") or "")
        provider, action = str(node.get("provider") or ""), str(node.get("name") or "")
        data = node.get("input") if isinstance(node.get("input"), dict) else {}
        if keyword in ("trigger", "action") and provider:
            obj = next((str(data[k]) for k in DIGEST_OBJECT_KEYS if isinstance(data.get(k), (str, int)) and str(data[k])), "")
            for key, value in data.items():                    # the fields the step selects, whatever it calls the list
                if isinstance(value, str) and "\n" in value and not key.endswith("table_list") and "_dp(" not in value:
                    items = [i.strip() for i in value.split("\n") if i.strip()]
                    if len(items) > DIGEST_LIST_INLINE or key.endswith("field_list"):
                        facts["selected"].setdefault((provider, obj), set()).update(items)
            settings = digest_input(data, facts)
            # A recipe keeps the readable name of a choice beside its ID (Airtable: table_id tblX... = "Programs", base_id
            # app... = "All Content Base"): shown after the value, so the plan can name a table, not an opaque ID.
            picked = node.get("dynamicPickListSelection") if isinstance(node.get("dynamicPickListSelection"), dict) else {}
            labels = {k: " ".join(str(v).split())[:60] for k, v in picked.items()
                      if isinstance(v, str) and v.strip() and isinstance(data.get(k), (str, int)) and str(data[k]).strip()
                      and "_dp(" not in str(data[k]) and " ".join(str(v).split()) != str(data[k]).strip()}
            if labels:
                settings = [(x + " (" + labels[x.split("=", 1)[0]] + ")") if "=" in x and x.split("=", 1)[0] in labels else x
                            for x in settings]
            if keyword == "action" and provider not in DIGEST_NOT_APPS:       # the fields the step sets (what it writes)
                keys = {x.split("=", 1)[0] for x in settings if "=" in x and not x.endswith("=(hidden)")}
                facts["set"].setdefault((provider, obj), set()).update(k for k in keys if k not in DIGEST_NOT_FIELDS)
            if provider not in DIGEST_NOT_APPS and obj and "_dp(" not in obj and recipe.get("id"):
                facts.setdefault("touch", {}).setdefault((provider, obj.strip().lower()), set()).add(recipe["id"])
                filters = facts.setdefault("filters", {}).setdefault((provider, obj.strip().lower()), set())
                reads_here = keyword == "action" and READ_ONLY_WORDS.search(action.replace("_", " ")) \
                    and not NOT_READ_ONLY.search(action.replace("_", " "))
                for skey, sval in data.items():          # a search's search_fields: {fldX: <pill>} = it looks up by fldX
                    if reads_here and isinstance(sval, dict):
                        filters.update("{}.{}".format(skey, ck) for ck, cv in sval.items() if "_dp(" in str(cv))
                plain = facts.setdefault("settings", {}).setdefault((provider, obj.strip().lower()), {})
                for skey, sval in data.items():         # the step's own fixed choices (a base, a workspace...)
                    if isinstance(sval, (str, int)) and str(sval).strip() and "_dp(" not in str(sval) \
                            and len(str(sval)) <= 100 and "\n" not in str(sval) and not looks_secret(str(skey)):
                        plain.setdefault(str(skey), set()).add(str(sval).strip())
                facts.setdefault("names", {}).setdefault((provider, obj.strip().lower()), obj.strip())
                said = next((labels[k] for k in DIGEST_OBJECT_KEYS if k in labels and str(data.get(k)) == obj), "")
                if said:
                    facts.setdefault("labels", {}).setdefault((provider, obj.strip().lower()), said)
            if keyword == "action" and provider not in DIGEST_NOT_APPS and obj and "_dp(" not in obj:
                words = action.replace("_", " ")                 # the read actions, for project_read_actions
                if READ_ONLY_WORDS.search(words) and not NOT_READ_ONLY.search(words):
                    counts = facts.setdefault("reads", {}).setdefault((provider, obj.strip().lower()), {})
                    counts[action] = counts.get(action, 0) + 1
            if provider == "workato_recipe_function" and str(data.get("flow_id") or "") in (names or {}):
                settings.insert(0, "calls=" + str(names[str(data["flow_id"])]))
            lines.append("{}{} {}.{} {}".format("  " * depth, keyword, provider, action, "; ".join(settings)).rstrip())
        elif keyword in ("if", "elsif", "while_condition", "foreach", "repeat"):
            parts = []
            for item in data.get("conditions") or []:
                if isinstance(item, dict):
                    parts.append(" ".join(x for x in (digest_text(item.get("lhs") or "", facts), str(item.get("operand") or ""),
                                                       digest_text(item.get("rhs") or "", facts)) if x))
            if keyword == "foreach":
                parts = [digest_text(data.get("source") or node.get("source") or "", facts)]
            prefix = (str(data.get("operand")) + ": ") if data.get("operand") and len(parts) > 1 else ""
            lines.append("{}{} {}{}".format("  " * depth, keyword, prefix, "; ".join(parts)).rstrip())
        if keyword == "catch":                               # the error handling is noise for the plan
            return
        for child in node.get("block") or []:
            if isinstance(child, dict):
                walk(child, depth + (1 if keyword in ("if", "elsif", "foreach", "try", "repeat", "while_condition") else 0))
    walk(code, 0)
    text = "\n".join(l if len(l) <= DIGEST_LINE else l[:DIGEST_LINE - 4] + " ..." for l in lines)
    return (text if len(text) <= DIGEST_PER_RECIPE else text[:DIGEST_PER_RECIPE - 12].rstrip() + " ...(cut)"), False


def digest_fields(facts, total=DIGEST_FIELDS_TOTAL):
    """The field section: what the recipes select, then what they use, by app (and object)."""
    def line(label, names, room):
        shown, used = [], 0
        for name in sorted(names, key=str.lower):
            if used + len(name) + 2 > room:
                break
            shown.append(name)
            used += len(name) + 2
        return "{} ({}): {}{}".format(label, len(names), ", ".join(shown),
                                      " +{} more".format(len(names) - len(shown)) if len(shown) < len(names) else "")
    said = lambda app, obj: (" " + obj + (" (" + facts["labels"][(app, obj.strip().lower())] + ")"
                                         if (app, obj.strip().lower()) in (facts.get("labels") or {}) else "")) if obj else ""
    groups = [("selected " + app + said(app, obj), fields) for (app, obj), fields in sorted(facts["selected"].items())]
    groups += [("set by an action " + app + said(app, obj), fields)
               for (app, obj), fields in sorted(facts["set"].items()) if fields]
    groups += [("used " + app, fields) for app, fields in sorted(facts["used"].items())]
    room = max(total // max(len(groups), 1), 600)
    return "\n".join(line(label, fields, room) for label, fields in groups)


def recipe_digest(token, recipes, warnings, seconds=DIGEST_SECONDS, clock=None, reads=None, touch=None, fields_used=None,
                  object_names=None, settings=None, labels=None):
    """The digest of these recipes ([{id, name}]) for the plan job, or "" when none could be read (a warning says
    why; the plan then goes as before). Recipes are read in parallel, each by its own API call. `reads`, when
    given (a dict), is filled with {(app, object): {read action: number of steps}} from the same recipes."""
    clock = clock or time.time
    started = clock()
    headers = _workato_headers(token)
    items = [r for r in recipes if isinstance(r, dict) and r.get("id")]
    names = {str(r["id"]): str(r.get("name") or "") for r in items}

    def read(item):
        if clock() - started > seconds:
            return item, None, "not read in time"
        body, error = _request(WORKATO_API + "/recipes/{}".format(item["id"]), headers)
        return item, body, error
    results, failed = {}, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=DIGEST_WORKERS) as pool:
        for item, body, error in pool.map(read, items):
            if isinstance(body, dict) and body.get("code"):
                results[item["id"]] = body
            else:
                failed.append((str(item.get("name")), _text(error or "no code", 60)))
    facts = {"selected": {}, "used": {}, "set": {}}
    blocks, skills, used, left = [], 0, 0, []
    for item in items:
        recipe = results.get(item["id"])
        if not recipe:
            continue
        text, is_skill = digest_recipe(recipe, names, facts)
        if is_skill:
            skills += 1
        elif text and used + len(text) + 1 <= DIGEST_RECIPES_TOTAL:
            blocks.append(text)
            used += len(text) + 1
        elif text:
            left.append(str(item.get("name")))
    if fields_used is not None:              # {(app, object): {fields the recipes select or set on it}}
        for part in ("selected", "set"):
            for (app, obj), names in (facts.get(part) or {}).items():
                if obj:
                    fields_used.setdefault((app, obj.strip().lower()), set()).update(
                        n for n in names if re.match(r"^[A-Za-z][A-Za-z0-9_]*$", str(n)))
    if settings is not None:                 # plus "__filters__": nested fields the steps fill from a datapill
        for key, nested in (facts.get("filters") or {}).items():
            settings.setdefault(key, {}).setdefault("__filters__", set()).update(nested)
    if settings is not None:                 # {(app, object): {setting: {values the recipes give it}}}
        for key, plain in (facts.get("settings") or {}).items():
            mine = settings.setdefault(key, {})
            for skey, values in plain.items():
                mine.setdefault(skey, set()).update(values)
    if object_names is not None:             # {(app, object lower case): the object as the recipes write it}
        object_names.update(facts.get("names") or {})
    if labels is not None:                   # {(app, object lower case): the readable name the recipe shows for it}
        labels.update(facts.get("labels") or {})
    if touch is not None:                    # {(app, object): {recipe ids whose steps work on it}}
        for key, ids in (facts.get("touch") or {}).items():
            touch.setdefault(key, set()).update(ids)
    if reads is not None:
        for key, counts in (facts.get("reads") or {}).items():
            merged = reads.setdefault(key, {})
            for action, n in counts.items():
                merged[action] = merged.get(action, 0) + n
    if failed:
        warnings.append("recipe digest: could not read {} recipe(s): {}".format(
            len(failed), "; ".join("{} ({})".format(*f) for f in failed[:3])))
    if not blocks:
        return ""
    head = "{} of {} recipes ({} existing skills left out{}{})".format(
        len(blocks), len(items), skills,
        "; not read: " + ", ".join(f[0] for f in failed[:6]) if failed else "",
        "; no room for: " + ", ".join(left[:6]) if left else "")
    return "\n".join([head, "FIELDS", digest_fields(facts), "RECIPES"] + blocks)


def plan_digest_for(ctx, row, state):
    """The recipes' digest for the plan job when `plan_digest` is on, else "" (the task is then as before).
    Never raises: a failure is a warning and the plan goes as before."""
    inputs = getattr(ctx, "input", None) or {}
    if state.get("job") != JOB_PLAN or state.get("data_tables_only") or plan_digest_mode(inputs.get("plan_digest")) != "on":
        return ""
    warnings = getattr(ctx, "warnings", None)
    warnings = warnings if warnings is not None else []
    try:
        return recipe_digest(ctx.workato_token, _load_list(row.get("recipes")), warnings)
    except Exception as exc:                                                  # noqa: BLE001
        warnings.append("recipe digest: " + _text(repr(exc), 120))
        return ""


# A plan entry often names no `action` (Integra is asked to copy one from a recipe, and often does not). For many
# connectors several read actions then score the same (Salesforce: search_sobjects, search_sobjects_soql...) and
# choose_operation would give up. The project's own recipes already show which read action each app and object is
# looked up with: that settles a tie. Read once per setup (the same reads as the digest), kept in the state as
# {"app|object": action}. Nothing is typed per connector.
PROJECT_READS_SECONDS = 10      # the read happens inside a skill's Python call (cut at 90 s)
PROJECT_READS_MAX = 60


def project_read_actions(ctx, row, state):
    """{"app|object": the read action the project's recipes use most for it}, read once and kept in
    state["project_reads"] (possibly {}). Never raises: a failure is a warning and {}."""
    if isinstance(state.get("project_reads"), dict):
        return state["project_reads"]
    found, best, touch, used, names, plain, said = {}, {}, {}, {}, {}, {}, {}
    try:
        recipe_digest(ctx.workato_token, _load_list(row.get("recipes")), ctx.warnings,
                      seconds=PROJECT_READS_SECONDS, reads=found, touch=touch, fields_used=used, object_names=names,
                      settings=plain, labels=said)
    except Exception as exc:                                                  # noqa: BLE001
        ctx.warnings.append("project read actions: " + _text(repr(exc), 120))
    for (app, obj), counts in sorted(found.items()):
        if len(best) >= PROJECT_READS_MAX:
            break
        best["{}|{}".format(app, obj)] = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    state["project_reads"] = best
    state["project_touch"] = {"{}|{}".format(app, obj): sorted(ids)[:10]
                              for (app, obj), ids in sorted(touch.items())[:PROJECT_READS_MAX]}
    state["project_fields"] = {"{}|{}".format(app, obj): sorted(f for f in fields if not OPAQUE_FIELD.match(str(f)) and str(f) not in NOT_RECORD_FIELDS)[:PROJECT_FIELDS_MAX]
                               for (app, obj), fields in sorted(used.items())[:PROJECT_READS_MAX]
                               if any(not OPAQUE_FIELD.match(str(f)) and str(f) not in NOT_RECORD_FIELDS for f in fields)}
    state["project_objects"] = {"{}|{}".format(app, obj): name for (app, obj), name in sorted(names.items())[:PROJECT_READS_MAX]}
    state["project_labels"] = {"{}|{}".format(app, obj): label for (app, obj), label in sorted(said.items())[:PROJECT_READS_MAX]}
    # a setting every recipe gives the same value on this record (Airtable's base_id): Python may use it when the
    # lookup requires it and the plan does not give it
    state["project_filters"] = {"{}|{}".format(app, obj): sorted(vals.get("__filters__") or [])[:10]
                                for (app, obj), vals in sorted(plain.items())[:PROJECT_READS_MAX] if vals.get("__filters__")}
    state["project_settings"] = {"{}|{}".format(app, obj): {k: next(iter(v)) for k, v in sorted(vals.items())
                                                            if len(v) == 1 and k != "__filters__" and not OPAQUE_FIELD.match(str(k))}
                                 for (app, obj), vals in sorted(plain.items())[:PROJECT_READS_MAX]}
    state["project_settings"] = {k: dict(list(v.items())[:30]) for k, v in state["project_settings"].items() if v}
    return best


# There is always a fallback for the plan: when Integra's plan answer is bad twice (blank, an error, unreadable, or no
# skill for a new genie), the console plans from what the project's recipes do (the same reads as the digest): one
# lookup skill per record the recipes work with, most-used first, keyed by the record's ID and, when the recipes use
# one, its number / name / email; the fields the recipes use as returns. Skills the genie already has are left out.
# The build, the test runs and the AI repair then go on as for Integra's plan. Data tables are left to Integra.
PLAN_FALLBACK_AFTER = 2          # bad plan answers before the console plans itself
HUMAN_KEYS = ("name", "number", "email", "tranid", "entityid", "documentnumber", "externalid", "key", "code", "title")


def _snake(field):
    return "_".join(re.findall(r"[a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(field)).lower()))


def _singular(word):
    """A table's readable name as one record: Programs -> program, Categories -> category, Addresses -> address."""
    word = str(word or "")
    irregular = {"people": "person", "children": "child", "men": "man", "women": "woman", "data": "data"}
    if word.lower() in irregular:
        return irregular[word.lower()]
    for plural, single in (("ies", "y"), ("sses", "ss"), ("ches", "ch"), ("shes", "sh"), ("xes", "x")):
        if word.endswith(plural) and len(word) > len(plural) + 1:
            return word[:-len(plural)] + single
    if word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
        return word[:-1]
    return word


def record_word_of(obj, said=""):
    """The record's word for a skill name: from the readable name the recipes show for it when there is one (Airtable's
    "Programs" -> program), otherwise from the object (Content_Management__c -> content_management)."""
    if said:
        words = re.findall(r"[A-Za-z0-9]+", said)
        if words:
            words[-1] = _singular(words[-1])
            return "_".join(w.lower() for w in words)
    return record_word(obj)


OPAQUE_FIELD = re.compile(r"^fld[A-Za-z0-9]{10,}$")          # Airtable's field IDs: not a name anyone can use
# what a step sets that is a setting of the step, not a field of the record (so never a skill's `returns`)
NOT_RECORD_FIELDS = {"base_id", "table_id", "base", "table", "fieldsToMergeOn", "typecast", "offset", "limit", "view", "page_size",
                     "max_records", "maxRecords", "pageSize", "select_fields", "filterByFormula", "sort", "return_fields_by_field_id"}


def python_plan(ctx, row, state, only_apps=None, per_app=None):
    """(plan entries, project notes) made from the project's recipes, for when Integra gives no usable plan, and to fill in
    the systems it left out. only_apps limits it to those apps; per_app is the most entries one app may get."""
    project_read_actions(ctx, row, state)
    touch = state.get("project_touch") or {}
    objects = state.get("project_objects") or {}
    fields_by = state.get("project_fields") or {}
    labels_by = state.get("project_labels") or {}
    have = {norm(n) for n in (state.get("existing") or [])}
    entries, notes, per = [], [], {}
    for key, ids in sorted(touch.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        app, low = key.split("|", 1)
        if app in NOT_APP_PROVIDERS or app.startswith("workato") or app in NO_CONNECTION_APPS:
            continue
        if only_apps is not None and app not in only_apps:
            continue
        obj = objects.get(key) or low
        word = record_word_of(obj, labels_by.get(key, "")) or "record"
        label = provider_label(app)
        fields = [f for f in (fields_by.get(key) or []) if not OPAQUE_FIELD.match(str(f)) and str(f) not in NOT_RECORD_FIELDS]
        notes.append("- {} {} ({}): used by {} recipe{}{}".format(
            label, obj, word.replace("_", " "), len(ids), "" if len(ids) == 1 else "s",
            "; fields: " + ", ".join(fields[:25]) if fields else ""))
        name = "Get {} from {}".format(word.replace("_", " "), label)
        if norm(name) in have or len(entries) >= MAX_SKILLS or (per_app is not None and per.get(app, 0) >= per_app):
            continue
        per[app] = per.get(app, 0) + 1
        inputs = [{"name": word + "_id", "description": "The {}'s record ID".format(word.replace("_", " "))}]
        human = next((f for f in fields if norm(f) in HUMAN_KEYS or norm(f) in (norm(word) + "number", norm(word) + "name")), None)
        if human:
            snake = _snake(human)
            snake = word + "_" + snake if snake in ("name", "number", "key", "code", "title") else snake
            if re.match(r"^[a-z][a-z0-9_]*$", snake) and snake != word + "_id":
                inputs.insert(0, {"name": snake, "field": human,
                                  "description": "The {}'s {}".format(word.replace("_", " "), human)})
        entries.append({"name": name, "system": label, "connector": app, "object": obj,
                        "description": "Looks up a {} in {} by its {}.".format(
                            word.replace("_", " "), label, " or ".join([human] if human else []) + (" or ID" if human else "ID")),
                        "inputs": inputs, "returns": [{"name": f} for f in fields[:PROJECT_FIELDS_MAX]],
                        "notes": "planned by the console from the project's recipes"})
    return entries, "\n".join(notes[:20])


# 2026-12-09, the user's rule (an Airtable genie whose skill picker held only Salesforce skills): a plan covers EVERY system
# the project's recipes work with, the one data comes from and the one it goes to, not just the one with the most objects.
# Integra is asked to (integra.md); the console checks, and fills in a system the plan left out from the recipes (the same
# reads as the fallback plan), skills the genie already has are dropped, and a plan over the limit is cut evenly across the
# systems instead of by order. `plan_systems` = on | off, blank = on; off = Integra's plan as it comes.
PLAN_SYSTEMS_MODES = ("on", "off")
PLAN_SYSTEMS_DEFAULT = "on"
PLAN_FILL_PER_SYSTEM = 3          # most skills the console adds for one system the plan left out


def plan_systems_mode(value):
    """"on" or "off": the `plan_systems` input, blank = PLAN_SYSTEMS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in PLAN_SYSTEMS_MODES else PLAN_SYSTEMS_DEFAULT


def balanced(plan, limit):
    """At most `limit` entries, taken one system at a time in turn (each system's own order kept), so a system with many
    objects cannot push the others out. The result keeps the plan's original order."""
    if len(plan) <= limit:
        return list(plan)
    groups, order = {}, []
    for number, spec in enumerate(plan):
        app = plan_app(spec)
        if app not in groups:
            groups[app] = []
            order.append(app)
        groups[app].append(number)
    keep = set()
    while len(keep) < limit and any(groups.values()):
        for app in order:
            if groups[app] and len(keep) < limit:
                keep.add(groups[app].pop(0))
    return [spec for number, spec in enumerate(plan) if number in keep]


def plan_notes_line(notes):
    """What the console changed in Integra's plan, as a line under the card's title ("" when nothing)."""
    return "\n:information_source: " + "; ".join(n[:1].upper() + n[1:] for n in notes) + "." if notes else ""


def complete_plan(ctx, row, state, plan, limit=MAX_SKILLS):
    """(plan, notes): the plan without skills the genie already has, with entries from the recipes for every system it
    left out, and cut evenly to `limit`. notes say what was changed (for the warnings and the card). Never raises."""
    notes = []
    try:
        have = {norm(n) for n in (state.get("existing") or [])}
        kept = [spec for spec in plan if norm(spec.get("name")) not in have]
        if len(kept) < len(plan):
            notes.append("{} skill{} the genie already has left out".format(len(plan) - len(kept), "" if len(plan) - len(kept) == 1 else "s"))
        project_read_actions(ctx, row, state)
        touch = state.get("project_touch") or {}
        apps = sorted({key.split("|", 1)[0] for key in touch
                       if key.split("|", 1)[0] not in NOT_APP_PROVIDERS and not key.split("|", 1)[0].startswith("workato")
                       and key.split("|", 1)[0] not in NO_CONNECTION_APPS})
        covered = {plan_app(spec) for spec in kept}
        existing_text = " ".join(norm(n) for n in (state.get("existing") or []))
        missing = [a for a in apps if a not in covered and norm(provider_label(a)) not in existing_text]
        if missing:
            added, _notes = python_plan(ctx, row, state, only_apps=set(missing), per_app=PLAN_FILL_PER_SYSTEM)
            added = [e for e in added if norm(e.get("name")) not in {norm(k.get("name")) for k in kept}]
            if added:
                kept += added
                notes.append("{} skill{} added for {} that the plan had none for".format(
                    len(added), "" if len(added) == 1 else "s",
                    ", ".join(sorted({provider_label(plan_app(e)) for e in added}))))
            for app in missing:
                if not any(plan_app(e) == app for e in added):
                    notes.append("{}: the recipes show no record to look up".format(provider_label(app)))
        return balanced(kept, limit), notes
    except Exception as exc:                                                  # noqa: BLE001
        ctx.warnings.append("plan systems: " + _text(repr(exc), 160))
        return plan, notes


def with_project_fields(ctx, row, state, spec):
    """spec with every field the project's recipes select or set on its app and object added to its returns
    (skill_returns = fields), the plan's own first. spec unchanged when the recipes show none."""
    project_read_actions(ctx, row, state)
    app = str(spec.get("connector") or spec.get("connection_provider") or "").strip().lower()
    obj = str(spec.get("object") or "").strip().lower()
    extra = (state.get("project_fields") or {}).get("{}|{}".format(app, obj)) or []
    have = [r for r in spec.get("returns") or [] if isinstance(r, dict) and r.get("name")]
    names = {str(r["name"]) for r in have}
    more = [{"name": n} for n in extra if n not in names]
    return dict(spec, returns=(have + more)[:PROJECT_FIELDS_MAX]) if more else spec


def with_project_action(ctx, row, state, spec):
    """spec with `project_action` (the read action the project's recipes use for its app and object) when the
    plan names no action of its own; spec unchanged otherwise."""
    app = str(spec.get("connector") or spec.get("connection_provider") or "").strip().lower()
    if str(spec.get("action") or (spec.get("lookup") or {}).get("action") or "").strip():
        obj_named = str(spec.get("object") or "").strip().lower()
        project_read_actions(ctx, row, state)
        given = (state.get("project_settings") or {}).get("{}|{}".format(app, obj_named)) if app and obj_named else None
        return dict(spec, project_settings=given) if given else spec
    obj = str(spec.get("object") or "").strip().lower()
    hint = project_read_actions(ctx, row, state).get("{}|{}".format(app, obj)) if app and obj else None
    given = (state.get("project_settings") or {}).get("{}|{}".format(app, obj)) if app and obj else None
    spec = dict(spec, project_settings=given) if given else spec
    filters = (state.get("project_filters") or {}).get("{}|{}".format(app, obj)) if app and obj else None
    spec = dict(spec, project_filters=filters) if filters else spec
    objects = [v for k, v in (state.get("project_objects") or {}).items() if k.startswith(app + "|")] if app else []
    spec = dict(spec, project_objects=objects[:60]) if objects else spec
    return dict(spec, project_action=hint) if hint else spec


# After Python pushes a skill it runs it, as a genie would, with test_recipe (Workato's own MCP tool): with a real key
# taken from a recent job of the project (a record of the same app and object), with a made-up value (on a field that
# is not an ID: a made-up ID is an error in some apps) and with no input. The card then says what came back, which of
# the fields were empty for that record, or the real error. Values are only used for the runs: never shown or kept.
# The `skill_test` input = on | off, blank = on; off = no test run, as before.
SKILL_TEST_MODES = ("on", "off")
SKILL_TEST_DEFAULT = "on"
SAMPLE_RECIPES_MAX = 60         # recipes whose recent jobs are searched for a real record
SAMPLE_JOBS = 2                 # newest successful jobs listed per recipe
SAMPLE_DETAILS = 60             # job details read (old jobs have lost their step details); 16 missed an account
SAMPLE_SECONDS = 45
SAMPLE_WORKERS = 6
TEST_CONTEXT = {"genie_id": "skill-test", "genie_name": "skill test", "conversation_id": "skill-test",
                "call_id": "skill-test", "app_type": "skill_test", "app_user_id": "skill-test", "user_id": "skill-test",
                "user_name": "Genie console skill test", "user_email": "skill-test@example.com", "user_group_ids": []}
MADE_UP_VALUE = "zz-no-such-record-skill-test"
TEST_POLLS = 8                  # get_recipe_test_status calls after an IN_PROGRESS answer
TEST_POLL_SECONDS = 3


def skill_test_mode(value):
    """"on" or "off": the `skill_test` input, blank = SKILL_TEST_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_TEST_MODES else SKILL_TEST_DEFAULT


def _filled(value):
    return value not in (None, "", [], {}) and not (isinstance(value, str) and not value.strip())


def _sample_from(value, fields, prefer=(), depth=0):
    """((filter fields found, preferred fields filled), {field: value}) of the best record in a step's output: the one
    with the most of `fields` (what the skill filters on), then the most of `prefer` (what it returns) filled, so the
    test shows the fields at work. ((0, 0), {}) when there is none."""
    best = ((0, 0), {})
    if depth > 5:
        return best
    if isinstance(value, dict):
        # the filter field and the record's field may differ in case ('id' in a get-by-ID's input, 'Id' on the record)
        by_norm = {norm(k): v for k, v in value.items()}
        here = {f: by_norm[norm(f)] for f in fields
                if isinstance(by_norm.get(norm(f)), (str, int)) and str(by_norm.get(norm(f))).strip()}
        if here:
            best = ((len(here), sum(1 for f in prefer if _filled(value.get(f)))), here)
        children = value.values()
    elif isinstance(value, list):
        children = value[:20]
    else:
        children = ()
    for inner in children:
        found = _sample_from(inner, fields, prefer, depth + 1)
        if found[0] > best[0]:
            best = found
    return best


def find_sample(token, recipe_ids, app, obj, fields, seconds=SAMPLE_SECONDS, clock=None, prefer=()):
    """{field: value} of one real record of this app and object, from the newest successful jobs of these recipes:
    a step of the same app whose settings name the object, and in its output a record that has the fields the
    skill filters on. First the newest jobs of every recipe are listed (in parallel), then the newest of them all
    are read: Workato drops the step details of old jobs, so a recent one is where a record still is. Of the records
    found, the one with the most of `prefer` (the fields the skill returns) filled wins; a tie goes to the newest.
    {} when none is found in time."""
    clock = clock or time.time
    started, headers, obj_norm = clock(), _workato_headers(token), norm(obj)
    ids = [i for i in dict.fromkeys(recipe_ids) if i][:SAMPLE_RECIPES_MAX]

    def newest(recipe_id):
        if clock() - started > seconds:
            return []
        body, error = _request(WORKATO_API + "/recipes/{}/jobs?per_page={}&status=succeeded".format(
            recipe_id, SAMPLE_JOBS), headers)
        return [] if error else [(str(j.get("started_at") or ""), recipe_id, j.get("id"))
                                 for j in _items(body, "items", "data")[:SAMPLE_JOBS] if j.get("id")]

    def sample_of(job):
        best = ((0, 0), {})
        if clock() - started > seconds:
            return best
        _when, recipe_id, job_id = job
        detail, error = _request(WORKATO_API + "/recipes/{}/jobs/{}".format(recipe_id, job_id), headers)
        for line in ((detail or {}).get("lines") or []) if not error else []:
            settings = line.get("input") if isinstance(line.get("input"), dict) else {}
            if str(line.get("adapter_name") or "") != app or not any(
                    norm(settings.get(k)) == obj_norm for k in DIGEST_OBJECT_KEYS if isinstance(settings.get(k), (str, int))):
                continue
            found = _sample_from(line.get("output"), fields, prefer)
            if found[0] > best[0]:
                best = found
        return best
    with concurrent.futures.ThreadPoolExecutor(max_workers=SAMPLE_WORKERS) as pool:
        jobs = sorted((job for listed in pool.map(newest, ids) for job in listed), reverse=True)[:SAMPLE_DETAILS]
        best = ((0, 0), {})
        for found in pool.map(sample_of, jobs):           # newest first: a later one must be strictly better
            if found[0] > best[0]:
                best = found
    return best[1]


def parse_test_run(text):
    """(status, error, result) of a test_recipe answer: the job's status, its error, and what its last
    workflow_return_result step returned ({} when it never got there)."""
    status = (re.search(r"Status:\s*(\w+)", text or "") or [None, ""])[1].upper()
    block = re.search(r"```json\s*(\{.*\})\s*```", text or "", re.S)
    try:
        job = json.loads(block.group(1)) if block else {}
    except ValueError:
        job = {}
    result = {}
    for line in job.get("lines") or []:
        if line.get("adapter_operation") == "workflow_return_result":
            result = ((line.get("input") or {}).get("result") or {}) if isinstance(line.get("input"), dict) else {}
    error = job.get("error") or ("" if status in ("SUCCEEDED", "") else "the test job " + status.lower())
    if job.get("status") and str(job.get("status")).lower() not in ("succeeded", "success"):
        status = "FAILED"
    return status, " ".join(str(error or "").split()), result


def _yes(value):
    return value is True or str(value).strip().lower() == "true"


def test_skill(mcp, recipe_id, mapped, sample, record="record", clock=None, deadline=None):
    """Run the pushed skill: with each real key in `sample` ({field: value}, at most two), a made-up value on a field
    that is not an ID, and no input. Returns {"text": one line for the card, "ok": False when a run errored or
    answered wrongly}. Never raises."""
    clock = clock or time.time
    runs = []
    for name, field in list(mapped.items()):
        if field in sample and len([r for r in runs if r[0] == "real"]) < 2:
            runs.append(("real", name, {name: str(sample[field])}))
    plain = [n for n, f in mapped.items() if norm(f) not in RECORD_ID_NORMAL]
    if plain:
        runs.append(("made-up", plain[0], {plain[0]: MADE_UP_VALUE}))
    runs.append(("none", "", {}))
    real, problems, checked, filled_all, whole_json = [], [], [], None, False
    for kind, name, params in runs:
        if deadline is not None and clock() > deadline - 10:
            problems.append("not every test run finished in time")
            break
        try:
            status, error, result = parse_test_run(mcp.call("test_recipe", recipe_id=int(recipe_id),
                                                            trigger_event={"context": TEST_CONTEXT, "parameters": params}))
            for _poll in range(TEST_POLLS):            # a slow run answers IN_PROGRESS: ask again until it has finished
                if status not in ("IN_PROGRESS", "PENDING", "RUNNING") or (deadline is not None and clock() > deadline - 8):
                    break
                time.sleep(TEST_POLL_SECONDS)
                status, error, result = parse_test_run(mcp.call("get_recipe_test_status", recipe_id=int(recipe_id)))
        except SkillFailed as exc:
            status, error, result = "FAILED", str(exc), {}
        if status != "SUCCEEDED":
            problems.append("the run {} failed: {}".format(
                "with a real {}".format(name) if kind == "real" else "with a made-up value" if kind == "made-up"
                else "with no input", _text(error or status or "no answer", 160)))
            continue
        fields = {k: v for k, v in result.items() if k not in ("found", "message")}
        if set(fields) == {"response"}:                  # returns_mode record: the whole record as one JSON string
            raw = str(fields["response"] or "")
            try:
                record_ = json.loads(raw) if raw.strip() else {}
            except (TypeError, ValueError):
                # the test tool shows a value's first 1,000 characters only ('...(truncated here)'): a cut-off JSON
                # object is the record, too long to show whole
                record_ = "cut" if raw.lstrip().startswith("{") and raw.rstrip().endswith("(truncated here)") else None
            if kind == "real" and _yes(result.get("found")):
                if record_ is None or record_ == {}:
                    problems.append("the record in `response` is not readable JSON")
                    continue
                if not any(str(v) in raw for v in params.values()):
                    problems.append("`response` does not hold the {} asked for by {}".format(record, name))
                    continue
                if record_ == "cut":
                    real.append(name)
                    whole_json = True
                    continue
            fields = {k: v for k, v in (record_ if isinstance(record_, dict) else {}).items() if k != "attributes"}
        if kind == "real":
            if _yes(result.get("found")):
                empty = sorted(k for k, v in fields.items() if v in (None, ""))
                real.append(name)
                filled_all = (len(fields) - len(empty), len(fields), empty)
            else:
                problems.append("a real {} from a recent job was not found by {}".format(record, name))
        elif kind == "made-up":
            (checked.append("not found") if not _yes(result.get("found"))
             else problems.append("a made-up {} was reported as found".format(name)))
        else:
            (checked.append("no input") if not _yes(result.get("found"))
             else problems.append("a call with no input was reported as found"))
    parts = []
    if real and whole_json and not filled_all:
        parts.append("Tested with a real {} (by {}): found; `response` holds that whole {} as JSON.".format(
            record, " and by ".join(real), record))
    elif real and filled_all:
        n, total, empty = filled_all
        parts.append("Tested with a real {} (by {}): found, {} of {} fields filled{}.".format(
            record, " and by ".join(real), n, total,
            "; empty for that {}: {}".format(record, _text(", ".join(empty), 160)) if empty and len(empty) <= 12 else
            " (the whole record came back)" if empty else ""))
    elif not sample:
        parts.append("Not tested with a real {}: no recent job shows one.".format(record))
    if checked:
        parts.append("{} answer{} right.".format(" and ".join(c.capitalize() if i == 0 else c for i, c in enumerate(checked)),
                                                 "s" if len(checked) > 1 else ""))
    if problems:
        parts.append("Check: " + "; ".join(problems) + ".")
    ok = not any("failed" in p or "reported as found" in p for p in problems)
    return {"ok": ok, "text": _text(" ".join(parts), 400)}


def skill_tester(ctx, row, state, spec, deadline=None):
    """The verify callable for build_skill: finds a real record (project_read_actions' list of the recipes that work
    on the object first, then every recipe of the setup) and runs test_skill. Never raises."""
    def verify(mcp, recipe_id, mapped):
        try:
            app = str(spec.get("connector") or spec.get("connection_provider") or "").strip().lower()
            obj = str(spec.get("object") or "").strip()
            project_read_actions(ctx, row, state)
            ids = list((state.get("project_touch") or {}).get("{}|{}".format(app, obj.lower())) or [])
            ids += [r.get("id") for r in _load_list(row.get("recipes")) if isinstance(r, dict) and r.get("id")]
            prefer = [str(r.get("name")) for r in spec.get("returns") or [] if isinstance(r, dict) and r.get("name")]
            sample = find_sample(ctx.workato_token, ids, app, obj, list(dict.fromkeys(mapped.values())),
                                 prefer=prefer) if mapped else {}
            record = (record_word(obj, spec.get("name")) or "record").replace("_", " ")
            return test_skill(mcp, recipe_id, mapped, sample, record, deadline=deadline)
        except Exception as exc:                                                  # noqa: BLE001
            return {"ok": True, "text": "Not tested: " + _text("{}: {}".format(type(exc).__name__, exc), 200)}
    return verify


def integra_task(row, key, state, shared_skills=(), spec=None, attach=(), notes="", naming=False,
                 connections=None, fields=False, digest="", history=(), ask_questions=False):
    """The task for Integra's current job, in the shape its job description
    expects (forge_genie_job_description.md). Change one, change the other.

    spec (the skill to build), attach (the built skills) and notes (the project
    notes) come from Integra's part rows; the outline in `state` has only names.

    naming=True adds SKILL_NAMING_NOTE to the plan and build_skill jobs (simple skill names).
    connections ({provider: {id, name}}) adds the connections to use to the build_skill job.
    fields=True adds SKILL_FIELDS_PLAN_NOTE to the plan job and SKILL_FIELDS_BUILD_NOTE to the
    build_skill job (a skill returns every field the recipes use, mapped one by one, not a short guess).

    shared_skills are attached to every genie as they are -- today the one
    analyst skill that hands recipe / job / table questions to the master
    genie, since a genie Integra creates has no AIRO MCP connection of its own."""
    persona = PERSONA_BY_KEY.get(row.get("persona")) or {}
    compact = lambda value: json.dumps(value if isinstance(value, list) else _load_list(value),
                                       separators=(",", ":"), ensure_ascii=False)
    job = state.get("job")
    if job == JOB_PLAN:
        job_lines = ["job: plan", "max_skills: {}".format(MAX_SKILLS),
                     "plan_scope: every object and system the recipes read or write, not only "
                     "the ones the purpose names"]
        if state.get("data_tables_only"):
            job_lines.append("data_tables_only: true")
        if ask_questions and not state.get("add_to") and not state.get("data_tables_only"):
            job_lines.append("hello_questions: " + HELLO_QUESTIONS_NOTE)
        if naming:
            job_lines.append("skill_naming: " + SKILL_NAMING_NOTE)
        if fields:
            job_lines.append("skill_fields: " + SKILL_FIELDS_PLAN_NOTE)
        if digest:
            job_lines.append("recipe_digest: " + DIGEST_NOTE)
        if state.get("add_to"):
            job_lines += ["mode: add_skills",
                          "existing_skills: " + json.dumps(state.get("existing") or [],
                                                           ensure_ascii=False)]
    elif job == JOB_SKILL:
        planned = state.get("plan") or []
        job_lines = ["job: build_skill",
                     "skill_number: {} of {}".format(
                         len([e for e in planned[:state.get("next", 0) + 1]
                              if e.get("state") != "skipped"]), len(wanted(state))),
                     "skill_spec: " + json.dumps(spec, ensure_ascii=False)]
        if naming:
            job_lines.append("skill_naming: " + SKILL_NAMING_NOTE)
        if fields:
            job_lines.append("skill_fields: " + SKILL_FIELDS_BUILD_NOTE)
        if connections:
            job_lines += ["connections: " + json.dumps(connections, ensure_ascii=False, separators=(",", ":")),
                          "connections_note: " + CONNECTIONS_NOTE]
    elif state.get("add_to"):
        # Skills added to a genie that is already live: attach them and nothing else.
        job_lines = ["job: create_genie", "mode: add_skills",
                     "genie_id: " + str(row.get("id") or ""),
                     "skills_to_attach: " + compact(list(attach))]
    else:
        kb = state.get("kb") or {}
        job_lines = ["job: create_genie",
                     "build_marker: <!-- genie-console:build {} -->".format(key),
                     *(["resume_genie_id: " + state["resume_genie_id"]]
                       if state.get("resume_genie_id") else []),
                     *(["retry_create: true"] if state.get("retry_create") else []),
                     "skills_to_attach: " + compact(list(attach)),
                     # The knowledge base made on the kb step: Integra writes when to use it
                     # into the genie's instructions.
                     *(["knowledge_base: " + json.dumps(
                         {k: kb.get(k) or "" for k in ("id", "name", "about", "use_when")},
                         ensure_ascii=False)] if kb.get("id") else []),
                     "project_knowledge: |",
                     *["  " + line for line in (notes or "").splitlines()]]
    return "\n".join([
        "<forge_request>",
        "setup_key: " + key,
        "session_id: forge-" + key[len(DRAFT_PREFIX):],
        "target_folder_id: " + str(state.get("folder_id")),
        "genie_name: " + (state.get("genie_name") or row.get("genie_name") or ""),
        "invoke_keyword: " + (row.get("invoke_keyword") or ""),
        "persona: " + (row.get("persona") or ""),
        "persona_instructions: " + persona.get("instructions", ""),
        "projects: " + compact(row.get("workato_projects")),
        "recipes: " + compact(row.get("recipes")),
        "lookup_tables: " + compact(row.get("lookup_tables")),
        "data_tables: " + compact(row.get("data_tables")),
        "shared_skills: " + compact(list(shared_skills)),
        "</forge_request>",
        "",
        "<purpose>",
        row.get("genie_purpose") or "",
        "</purpose>",
        "",
        "<forge_job>",
        *job_lines,
        # 2026-12-08, the user's rule: every new attempt sees what went wrong before, so it can fix more
        *(["previous_attempt_error: " + " ".join(str(state["retry_error"]).split())[:600]]
          if state.get("retry_count") and state.get("retry_error") else []),
        *(["previous_errors: " + json.dumps(list(history)[-8:], ensure_ascii=False, separators=(",", ":"))]
          if history else []),
        "</forge_job>",
        *(["", "<recipe_digest>", digest, "</recipe_digest>"] if digest else []),
    ])


# Creating the genie in Python. Integra (an LLM with MCP tools) used to do it and kept failing in ways
# nobody could fix from here: "Name has already been taken" on a retry it could not resume, a tool
# list that rejected its own folder lookup. The Workato API does all of it in a few calls, and each
# can be checked: find the genie by its build marker (or the ID kept from an earlier try; a genie that only
# shares the name is never touched), create it or update it, attach the skills, read it back. The `genie_creator` input = integra | python, blank = integra: nothing changes
# until it is set to python.
GENIE_CREATOR_MODES = ("integra", "python")
GENIE_CREATOR_DEFAULT = "integra"
GENIES_URL = WORKATO_API + "/agentic/genies"            # GET list (50 a page), POST create -> {"data": {"id"}}
GENIE_ASSIGN_SKILLS_URL = GENIE_API_URL + "/assign_skills"   # POST {"skill_ids": [..]}
GENIE_NAME_MAX = 35
GENIE_DESCRIPTION_MAX = 500
GENIE_PAGES = 20


def genie_creator_mode(value):
    """"integra" or "python": the `genie_creator` input, blank = GENIE_CREATOR_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in GENIE_CREATOR_MODES else GENIE_CREATOR_DEFAULT


def genie_build_marker(key):
    return "<!-- genie-console:build {} -->".format(key)


def genie_short_name(name):
    """Workato refuses a genie name over 35 characters: cut at a word when there is one."""
    name = " ".join(str(name or "").split())
    if len(name) <= GENIE_NAME_MAX:
        return name
    cut = name[:GENIE_NAME_MAX]
    return (cut.rsplit(" ", 1)[0] if " " in cut[10:] else cut).rstrip(" -,.:")


def genie_description(row):
    """One line, under 500 characters, from the purpose."""
    purpose = " ".join(str(row.get("genie_purpose") or "").split())
    return _text(purpose or "A channel genie that answers questions about Workato projects.",
                 GENIE_DESCRIPTION_MAX)


def genie_instructions(row, key, attach=(), notes="", shared=(), kb=None):
    """The sections integra.md asks Integra for (the seven of Workato's genie template, with the skills and what the
    genie knows as sections of their own), written from what the console already knows, plus the knowledge base
    section and the build marker. The same input always gives the same text."""
    persona = PERSONA_BY_KEY.get(row.get("persona")) or {}
    names = [str(p.get("name") or "").strip() for p in _load_list(row.get("workato_projects")) if isinstance(p, dict)]
    names = [n for n in names if n]
    purpose = str(row.get("genie_purpose") or "").strip()
    skills = ["- **{}**: {}".format(a.get("name"), " ".join(str(a.get("description") or "").split())
                                  or "Look up one record.") for a in attach if a.get("handle")]
    skills += ["- **{}**: for questions about recipes, jobs and tables. Hand the question over and use "
               "what comes back.".format(h.get("name") or ANALYST_SKILL_NAME) for h in shared]
    knows = [line.strip() for line in str(notes or "").splitlines() if line.strip()]
    sections = [
        "# What's my job?",
        persona.get("instructions", "").strip(),
        ("Here is what you were set up to do: " + purpose) if purpose else "",
        "",
        "# Who will need my help?",
        "People in the Slack channel{} asking about {}. They know their own work, not necessarily "
        "how the integrations are built.".format(
            "s" if len(setup_channels(row)) > 1 else "",
            ", ".join(names) if names else "the connected Workato projects"),
        "",
        "# How do I get things done?",
        "Each question arrives as `<genie_context>...</genie_context>` and then `<question>...</question>`. "
        "Follow the notes in the context (length, overviews, checks, charts). Use your previous answer "
        "in the thread as evidence for follow-ups within the same project. Keep the context private.",
        "",
        "Give a focused question a direct reply. For a full picture or a walkthrough, build a short "
        "structured report from the verified data flow and the field mappings you found.",
        "",
        "# What skills do I have?",
        "Your skills:" if skills else "You have no lookup skills: answer from what you know and say so.",
        *skills,
        "",
        "Look records up with a skill; never answer from memory what a skill can tell.",
        *(["", "# What do I know about these projects?"] + ["- " + line.lstrip("-* ").strip() for line in knows] if knows else []),
        "",
        "# What should I avoid?",
        "- Guessing. When you cannot answer, say briefly what you could not find.",
        "- Writing credentials, tokens or keys, or personal data nobody asked about.",
        "- Ending with an offer of a lookup or action none of your skills can do. Answer what was asked and stop.",
        "",
        "# What results do you want me to track?",
        "No specific metrics are tracked by this Genie.",
        "",
        "# How should I talk to people?",
        "Plain, short and friendly. Lead with the answer. Use Slack formatting, no jargon.",
        "",
        "# Any extra tips?",
        "None.",
    ]
    text = "\n".join(line for i, line in enumerate(sections) if line != "" or (i and sections[i - 1] != ""))
    text = with_kb_section(text.strip(), kb) if kb and kb.get("id") else text.strip()
    return text + "\n\n" + genie_build_marker(key)


def list_genies(headers):
    """Every genie the token can see: (list, error)."""
    found, total = [], None
    for page in range(1, GENIE_PAGES + 1):
        body, error = _request("{}?per_page=50&page={}".format(GENIES_URL, page), headers)
        if error:
            return found, error
        batch = _items(body, "data")
        found += batch
        total = (body or {}).get("total", total)
        if not batch or (total is not None and len(found) >= int(total)):
            break
    return found, None


def find_genie(genies, name, marker, resume_id="", folder=""):
    """(genie, conflict). The genie THIS setup already made: the ID kept from an earlier try, or the one
    whose instructions carry the build marker. Nothing else is ever reused or overwritten: a genie that
    only has the same name belongs to someone else, whichever folder it is in, and its ID comes back as
    the conflict so the console can say so."""
    for genie in genies:
        if resume_id and genie.get("id") == resume_id:
            return genie, ""
    for genie in genies:
        if marker in str(genie.get("instructions") or ""):
            return genie, ""
    lowered = name.strip().lower()
    for genie in genies:
        if str(genie.get("name") or "").strip().lower() == lowered:
            return None, str(genie.get("id") or "")
    return None, ""


def create_genie_python(token, row, key, state, attach, notes, shared, add_to=False, number_on_clash=False):
    """Make (or finish) the genie through the Workato API. Returns {genie_id, summary, error};
    error is "" when the genie exists with every skill on it. Every step is checked, and running it
    twice gives the same genie, so a retry never makes a second one."""
    headers = _workato_headers(token)
    handles = []
    for item in list(attach) + list(shared):
        handle = str(item.get("handle") or "").strip()
        if handle.startswith("skl-") and handle not in handles:
            handles.append(handle)
    out = {"genie_id": "", "summary": "", "error": ""}
    name = genie_short_name(state.get("genie_name") or row.get("genie_name"))

    if add_to:
        genie_id = str(row.get("id") or "")
        if not genie_id.startswith("gin-"):
            out["error"] = "The genie to add skills to has no Workato ID."
            return out
        out["genie_id"] = genie_id
    else:
        genies, error = list_genies(headers)
        if error:
            out["error"] = "Could not list genies: " + error
            return out
        marker = genie_build_marker(key)
        resume = state.get("resume_genie_id") or ""
        genie, conflict = find_genie(genies, name, marker, resume, state.get("folder_id") or "")
        if not genie and resume:                         # the list may not show it: ask for it by its ID
            body, error = _request(GENIE_API_URL.format(resume), headers)
            found = (body or {}).get("data") or {}
            if not error and found.get("id") == resume:
                genie, conflict = found, ""
        if not genie and conflict:                       # same name: ours only if its own instructions say so
            body, error = _request(GENIE_API_URL.format(conflict), headers)
            found = (body or {}).get("data") or {}
            if not error and marker in str(found.get("instructions") or ""):
                genie, conflict = found, ""
        instructions = genie_instructions(row, key, attach, notes, shared, state.get("kb"))
        fields = {"name": name, "description": genie_description(row), "instructions": instructions}
        if genie:
            genie_id = str(genie.get("id"))
            out["genie_id"] = genie_id         # known from here: a failure below still reports it
            _body, error = _request(GENIE_API_URL.format(genie_id), headers, fields, "PUT")
            if error:
                out["error"] = "Could not update the existing genie {}: {}".format(genie_id, error)
                return out
        elif conflict:
            out["error"] = ("A genie called \"{}\" already exists ({}) and this setup did not make it, so it is "
                            "left alone. Rename or delete it, or choose another name, then click Try again."
                            .format(name, conflict))
            return out
        elif not str(state.get("folder_id") or "").isdigit():
            out["error"] = "There is no valid folder to create the genie in (folder_id {!r}).".format(state.get("folder_id"))
            return out
        else:
            body, error = _request(GENIES_URL, headers, dict(fields, folder_id=int(state.get("folder_id"))), "POST")
            if error and number_on_clash and "already been taken" in error:
                # the name was taken between the check and now (or the list did not show it): number it once
                new = unique_name(name, [g.get("name") for g in genies] + [name], GENIE_NAME_MAX)   # the list may not show it
                body, error = _request(GENIES_URL, headers, dict(fields, name=new, folder_id=int(state.get("folder_id"))), "POST")
                if not error:
                    out["renamed"], name = (name, new), new
            genie_id = str(((body or {}).get("data") or {}).get("id") or "")
            if error or not genie_id.startswith("gin-"):
                out["error"] = "Could not create the genie: {}".format(error or "Workato returned no genie ID.")
                return out
        out["genie_id"] = genie_id

    if handles:
        _body, error = _request(GENIE_ASSIGN_SKILLS_URL.format(genie_id), headers, {"skill_ids": handles}, "POST")
        if error:
            out["error"] = "The genie {} exists, but its skills could not be attached: {}".format(genie_id, error)
            return out
    body, error = _request(GENIE_API_URL.format(genie_id), headers)
    genie = (body or {}).get("data") or {}
    if error or not genie:
        out["error"] = "Could not read genie {} back: {}".format(genie_id, error or "empty answer")
        return out
    if not add_to and (genie.get("name") != name or genie_build_marker(key) not in str(genie.get("instructions") or "")):
        out["error"] = "Genie {} was saved, but its name or instructions do not read back as sent.".format(genie_id)
        return out
    count = genie.get("skills_count")
    if handles and isinstance(count, int) and count < len(handles):
        out["error"] = "Genie {} has {} of the {} skills it should have.".format(genie_id, count, len(handles))
        return out
    out["summary"] = "Genie {} {} with {} skill{}.".format(
        genie_id, "updated" if add_to else "saved", len(handles), "" if len(handles) == 1 else "s")
    return out


# Building a skill in Python, through Workato's own MCP endpoint. Integra builds skills with MCP editing
# tools that its genie runtime does not always give it ("the builder tools are not available"), and the
# model fills the fields by guessing. This does the same work as plain code: the plan says WHAT the skill
# is (connector, action, the setting of the lookup, the fields to return); this asks the MCP HOW, for
# any connector: the operations (list_connector_operations), the lookup's input fields
# (get_input_schema), the datapills it returns (get_datapills). The tool's own "Inconsistencies detected"
# list has to be empty before the push. The `skill_builder` input = integra | python, blank = integra
# (nothing changes until it is set to python). With python, a skill the code cannot build for sure
# (SkillUnsupported) or that fails (SkillFailed) goes to Integra exactly as before.
SKILL_BUILDER_MODES = ("integra", "python")
SKILL_BUILDER_DEFAULT = "integra"


def skill_builder_mode(value):
    """"integra" or "python": the `skill_builder` input, blank = SKILL_BUILDER_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_BUILDER_MODES else SKILL_BUILDER_DEFAULT


# How a skill Python builds looks. `skill_shape` input = simple | old, blank = simple (2026-12-08, the user found
# the old one heavy and missing the record ID):
#   simple: 1 trigger -> 2 if any input is given -> 3 lookup -> 4 return (found = the lookup gave a record ID,
#           every field) / 5 else -> 6 return "give one of ...". The record's own ID is always one of the inputs
#           (`quote_id` for a Quote) when the plan left it out and the lookup has a record ID field to filter on.
#   old:    the nine steps as before (a second if on "found" with its own not-found return), the plan's inputs only.
SKILL_SHAPES = ("simple", "old")
SKILL_SHAPE_DEFAULT = "simple"


def skill_shape_mode(value):
    """"simple" or "old": the `skill_shape` input, blank = SKILL_SHAPE_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_SHAPES else SKILL_SHAPE_DEFAULT


# What a skill Python builds returns. `skill_returns` input = record | fields | old, blank = record (2026-12-08, the
# user's hard rule: skills returned only the few fields Integra's plan listed):
#   record: found, message and `response` = the whole record the lookup found, as one JSON string (a formula on the
#           record's own node), so the genie sees every field, whatever the plan said.
#   fields: one result field per field, for the plan's fields AND every field the project's recipes use for that
#           record (from the recipe digest), so nothing the sync relies on is missing.
#   old:    one result field per field the plan listed, as before.
SKILL_RETURNS = ("record", "fields", "old")
SKILL_RETURNS_DEFAULT = "record"
PROJECT_FIELDS_MAX = 120


def skill_returns_mode(value):
    """"record", "fields" or "old": the `skill_returns` input, blank = SKILL_RETURNS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_RETURNS else SKILL_RETURNS_DEFAULT


def record_node(key):
    """(datapill, is_list) of the whole record, from the datapill of its ID. Workato takes a datapill that ends on a
    field or on a whole list, never on one item of a list ('Unknown data field "First"', 2026-12-08 live): so for
    search_3['Quote'][0]['Id'] it is the list search_3['Quote'] (the formula takes its first record), and for
    get_3['record']['Id'] the object get_3['record']. ("", False) when the ID is the step's own top field."""
    node = re.sub(r"\['[^']*'\]$", "", str(key or ""))
    if node == key or "[" not in node:
        return "", False
    item = re.match(r"^(.*\])\[\d+\]$", node)
    return (item.group(1), True) if item else (node, False)


RECORD_FIELDS_MAX = 400


def record_formula(key, pills):
    """For a lookup whose record IS its output (a get-by-ID: get_3['Id']), where Workato takes no datapill for the whole
    output ("path '' doesn't exist", 2026-12-08 live): a formula that puts every top-level output of the record (fields,
    objects and lists, each a valid datapill) into one JSON object. "" when there are none."""
    step = (re.match(r"^(\w+)\[", str(key or "")) or [None, ""])[1]
    seen, parts, binds = set(), [], {}
    for path, _label, _kind in pills:
        keys = re.findall(r"\['([^']+)'\]", path)
        if not step or not path.startswith(step + "[") or len(keys) != 1 or re.search(r"\]\[\d+\]", path) \
                or keys[0] in seen or "'" in keys[0] or "\\" in keys[0] or '"' in keys[0]:
            continue
        seen.add(keys[0])
        name = "f{}".format(len(binds))
        binds[name] = path
        parts.append("'{}' => bindings.{}".format(keys[0], name))
        if len(binds) >= RECORD_FIELDS_MAX:
            break
    if not parts:
        return ""
    binds["found_id"] = key
    return 'ruby("bindings.found_id.present? ? {{{}}}.to_json : \'\'", bindings={{{}}})'.format(
        ", ".join(parts), ", ".join('"{}": {}'.format(n, p) for n, p in binds.items()))


def record_word(obj, name=""):
    """The record's own name as a snake_case word: SBQQ__Quote__c -> quote, Bill_to_Account__c -> bill_to_account.
    An object that is an opaque ID (Airtable's tblDzBbwG1vyTBsMT) takes the record from the skill's name instead
    ('Find program from Airtable' -> program), when one is given."""
    base = re.sub(r"__c$", "", str(obj or "").strip()).split("__")[-1]
    if name and re.fullmatch(r"[A-Za-z]{2,4}[A-Za-z0-9]{10,}", base) and re.search(r"\d", base):
        said = re.match(r"^\s*\w+\s+(.+?)\s+(?:from|in|on)\s+\S", str(name), re.I)
        if said:
            base = re.sub(r"\bby\s+\w+$", "", said.group(1)).strip()
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", base)
    return "_".join(re.findall(r"[a-z0-9]+", spaced.lower()))


MCP_URL = "https://app.workato.com/airo_mcp"
SKILL_TIME_BUDGET = 58          # seconds: a Workato Python step is cut at 90
SKILL_YIELD_AFTER = 22          # a stage that ends after this many seconds hands over to the next round of the loop


class SkillUnsupported(Exception):
    """This skill cannot be built deterministically (hand it to Integra); the message says why."""


class SkillFailed(Exception):
    """A tool call or a check failed; the message says where."""


class McpClient(object):
    """Calls Workato's MCP server over HTTP with the API token, as a plain JSON-RPC client. No LLM
    in between: the same tools Integra's genie was meant to call, called by code."""
    def __init__(self, token, session, url=MCP_URL, timeout=60, opener=None):
        self.token, self.session, self.url, self.timeout, self.count = token, session, url, timeout, 0
        self.opener = opener or urllib.request.urlopen
        self.deadline = None         # time.time() by which the whole job must be over: no call starts after it
        self.trace = None            # a list: every call is appended as (tool, seconds), for finding slow steps

    def call(self, tool, **args):
        """The text a tool answers. Raises SkillFailed when the call or the tool fails."""
        if tool.startswith("recipe_builder_") and tool not in ("recipe_builder_list_connector_operations",
                                                              "recipe_builder_search_connectors"):
            args.setdefault("session_id", self.session)
        self.count += 1
        timeout = self.timeout
        if self.deadline:
            left = self.deadline - time.time()
            if left < 2:
                raise SkillFailed("out of time before {}".format(tool))
            timeout = min(timeout, left)
        body = {"jsonrpc": "2.0", "id": self.count, "method": "tools/call",
                "params": {"name": tool, "arguments": args}}
        request = urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Authorization": "Bearer {}".format(self.token), "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream"})
        began = time.time()
        try:
            with self.opener(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8")
            if self.trace is not None:
                self.trace.append((tool, round(time.time() - began, 2)))
        except urllib.error.HTTPError as error:
            raise SkillFailed("{}: HTTP {} {}".format(tool, error.code, error.read().decode("utf-8", "replace")[:200]))
        except Exception as error:                                               # noqa: BLE001
            raise SkillFailed("{}: {}: {}".format(tool, type(error).__name__, str(error)[:200]))
        data_lines = [line[5:].strip() for line in raw.splitlines() if line.startswith("data:")]
        try:
            answer = json.loads(data_lines[-1] if data_lines else raw)
        except ValueError:
            raise SkillFailed("{}: the answer was not JSON".format(tool))
        if answer.get("error"):
            raise SkillFailed("{}: {}".format(tool, str(answer["error"])[:300]))
        result = answer.get("result") or {}
        text = "".join(part.get("text", "") for part in result.get("content") or [])
        if result.get("isError"):
            raise SkillFailed("{}: {}".format(tool, " ".join(text.split())[:300]))
        return text


INCONSISTENCY = re.compile(r"^\s*-\s*\[Step (\d+)\]\s*\[([^\]]+)\]\s*(.*)$")


def inconsistencies(text):
    """[(step, kind, message, path)] from the 'Inconsistencies detected' lines of an answer."""
    found = []
    for line in str(text or "").splitlines():
        match = INCONSISTENCY.match(line)
        if match:
            message = match.group(3).strip()
            path = re.search(r"at path (\S+)", message)
            found.append((int(match.group(1)), match.group(2).split(":")[-1], message, path.group(1) if path else ""))
    return found


def parse_operations(text):
    """{"actions": [(name, title)], "triggers": [...]} from list_connector_operations."""
    sections, current = {"actions": [], "triggers": []}, None
    for line in str(text or "").splitlines():
        head = line.strip().lower()
        if head.startswith("**actions"):
            current = "actions"
        elif head.startswith("**triggers"):
            current = "triggers"
        else:
            match = re.match(r"^\s*-\s*`([^`]+)`(?:\s*\([^)]*\))?:\s*(.*)$", line)
            if match and current:
                sections[current].append((match.group(1), match.group(2).strip()))
    return sections


TITLE_FILLER = {"get", "search", "find", "query", "lookup", "look", "up", "retrieve", "fetch", "read", "list", "select",
                "details", "detail", "by", "id", "specific", "records", "record", "a", "an", "the", "for", "of"}
# words that say nothing about WHICH thing an action reads: an action whose title has any other word that is not the
# record's own name reads something else ('Download attachment', 'Get object schema', 'Get report by ID')
TITLE_GENERIC = TITLE_FILLER | {"object", "objects", "sobject", "sobjects", "item", "items", "entry", "entries", "entity",
                                "using", "soql", "sql", "where", "clause", "v2", "custom", "standard", "single", "one",
                                "multiple", "many", "all", "with", "in", "from", "ids", "data", "information", "info"}
READ_ONLY_WORDS = re.compile(r"\b(get|search|find|query|lookup|look up|retrieve|fetch|read|list|select)\b", re.I)
NOT_READ_ONLY = re.compile(r"\b(create|update|upsert|delete|insert|add|remove|post|send|bulk|scheduled|trigger|"
                           r"merge|convert|close|cancel|approve|reject|assign|upload|export|import|run|execute|"
                           r"submit|publish|write|set)\b", re.I)


# 2026-12-08, the user's rule: when the connector has a QUERY action (Salesforce: "Search records using SOQL query
# WHERE clause"), a skill is built on it. A query needs one setting, the filter, which the builder writes itself from the
# inputs that were given, instead of every input having to be matched to a field of a structured search up front.
# `skill_lookup` input = query | search, blank = query; search = the structured search as before.
SKILL_LOOKUP_MODES = ("query", "search")
SKILL_LOOKUP_DEFAULT = "query"
QUERY_WORDS = re.compile(r"\b(?:soql|sql|query)\b", re.I)
WHERE_WORDS = re.compile(r"\b(?:where|clause|condition|filter)\b", re.I)
STRUCTURAL_FIELDS = {"limit", "offset", "requester_email", "batch_size", "order_by", "sort_by", "sort_order", "page", "page_size",
                     "sobject_name", "field_list", "table_list", "table_list_custom", "query", "view"}


def skill_lookup_mode(value):
    """"query" or "search": the `skill_lookup` input, blank = SKILL_LOOKUP_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_LOOKUP_MODES else SKILL_LOOKUP_DEFAULT


def is_where_query_op(name, title):
    """A read action that takes just a filter written as a query (a WHERE clause): the kind a skill can build on. A
    query action that needs the whole statement (SELECT ... FROM ...) is not."""
    text = "{} {}".format(str(name).replace("_", " "), title)
    return bool(QUERY_WORDS.search(text) and WHERE_WORDS.search(text) and READ_ONLY_WORDS.search(text)
                and not NOT_READ_ONLY.search(text))


def query_operation(operations):
    """The plainest filter-only query action of the connector, or ""."""
    found = [(len(re.findall(r"[a-z0-9]+", t.lower())), n) for n, t in operations if is_where_query_op(n, t)]
    return sorted(found)[0][1] if found else ""


def read_operations(mcp, connector):
    """[(name, title)] of a connector's actions (several pages)."""
    ops = parse_operations(mcp.call("recipe_builder_list_connector_operations", connectors=[connector], limit=100))["actions"]
    for page in range(2, 6):
        more = parse_operations(mcp.call("recipe_builder_list_connector_operations", connectors=[connector],
                                         limit=100, page=page))["actions"]
        if not more or len(ops) >= 400:
            break
        ops += more
    return ops


def object_fields(fields):
    """{field: info} of a structured search's input fields that are the object's own (not pickers, limits or code)."""
    return {k: v for k, v in fields.items()
            if "." not in k and (v or {}).get("control") not in ("select", "multiselect", "code") and k not in STRUCTURAL_FIELDS
            and not k.startswith("include_")}


def field_kind(info):
    """string | number | date | datetime | boolean of a field, from its schema type and control."""
    kind, control = str((info or {}).get("type") or ""), str((info or {}).get("control") or "")
    if kind in ("integer", "number") or control in ("integer", "number"):
        return "number"
    if kind == "date_time" or control == "date_time":
        return "datetime"
    if kind == "date" or control == "date":
        return "date"
    if kind == "boolean" or control == "checkbox":
        return "boolean"
    return "string"


RANGE_SUFFIX = (("after", ">="), ("since", ">="), ("from", ">="), ("min", ">="), ("start", ">="),
                ("before", "<="), ("until", "<="), ("to", "<="), ("max", "<="), ("end", "<="))


def match_field_loose(name, fields):
    """The ONE field whose words hold every word of the input (extra words allowed), else "": `coursera_id` ->
    Contact_Coursera_Id__c. Used only for a query, where a wrong guess is caught by the test run."""
    want = words(name) - OVERLAP_NOISE
    if not want:
        return ""
    hits = [k for k, v in fields.items() if want <= (words(k) | words((v or {}).get("label")))]
    return hits[0] if len(hits) == 1 else ""


def query_parts(inputs, fields, obj):
    """([(input, field, operator, kind)], dropped auto inputs) for a query on `fields` (the object's own). Raises
    SkillUnsupported for an input that matches no field."""
    parts, dropped = [], []
    for item in inputs:
        name, operator, base = item["name"], "=", item["name"]
        hint = str(item.get("field") or "").strip()
        for suffix, op in RANGE_SUFFIX:
            found = re.match(r"^(.+?)_{}$".format(suffix), name)
            if found and not hint:
                operator, base = op, found.group(1)
                break
        if operator != "=" and not hint:
            # a range (created_after): only a date or number field can be one, so 'created' is CreatedDate, not CreatedById
            ranged = {k: v for k, v in fields.items() if field_kind(v) in ("date", "datetime", "number")}
            field = match_field(base, ranged, obj) or match_field_loose(base, ranged)
            if not field:                                    # no such field: it is a plain equality on the whole name
                operator, field = "=", (match_field(name, fields, obj) or match_field_loose(name, fields))
        else:
            field = hint if hint in fields else (match_field(name, fields, obj) or match_field(base, fields, obj)
                                                 or match_field_loose(base, fields))
        if not field:
            if item.get("auto"):
                dropped.append(item["name"])
                continue
            raise SkillUnsupported("input {} matches no field of {!r}: the plan has to say which field it filters on".format(name, obj))
        parts.append((name, field, operator, field_kind(fields[field])))
    return parts, dropped


def query_formula(parts, pill):
    """The WHERE clause as one formula: only the inputs given, joined with AND; text has its backslashes and single
    quotes escaped and is quoted, dates and numbers are cleaned and bare (a date-time gets the start or end of the day),
    booleans become true/false. Workato's formulas
    allow no `chr`, so the quote is written as text. The expression is Ruby source inside a single-quoted DSL string."""
    ruby_quote = '"' + "'" + '"'                              # Ruby source:  "'"
    escape = r'''.gsub("\\", "\\\\\\\\").gsub("'", "\\\\'")'''    # Ruby source: .gsub("\\", "\\\\").gsub("'", "\\'")
    pieces, binds = [], {}
    for index, (name, field, operator, kind) in enumerate(parts):
        var = "b{}".format(index)
        binds[var] = pill(name)
        value = "bindings.{}.to_s".format(var)
        if kind == "string":
            body = '"{} {} " + {q} + {v}{e} + {q}'.format(field, operator, q=ruby_quote, v=value, e=escape)
        elif kind == "number":
            body = '"{} {} " + {v}.gsub(/[^0-9.-]/, "")'.format(field, operator, v=value)
        elif kind == "date":
            body = '"{} {} " + {v}.split("T").first.gsub(/[^0-9-]/, "")'.format(field, operator, v=value)
        elif kind == "datetime":                              # Salesforce wants a full timestamp for a date-time field
            body = '"{} {} " + {v}.split("T").first.gsub(/[^0-9-]/, "") + "{t}"'.format(
                field, operator, v=value, t="T23:59:59Z" if operator == "<=" else "T00:00:00Z")
        else:
            body = '"{} {} " + ({v}.downcase == "true").to_s'.format(field, operator, v=value)
        pieces.append("(bindings.{}.present? ? {} : nil)".format(var, body))
    code = "[{}].compact.join(\" AND \")".format(", ".join(pieces))
    literal = "'" + code.replace("\\", "\\\\").replace("'", "\\'") + "'"      # a Python string literal for the DSL
    return "ruby({}, bindings={{{}}})".format(literal, ", ".join('"{}": {}'.format(k, v) for k, v in binds.items()))


def choose_operation(operations, spec):
    """The read-only action to look the record up with. spec["action"] wins when the connector has it.
    Otherwise score titles: search/find/query for a skill that filters, get/details for an ID lookup,
    and the object's own name. A tie is settled by spec["project_action"] (the action the project's own
    recipes use for this app and object) when it is one of the tied. Still unsure (a tie, or nothing
    read-only) = SkillUnsupported."""
    names = {name for name, _title in operations}
    wanted = str(spec.get("action") or "").strip()
    if wanted:
        if wanted in names:
            return wanted
        raise SkillUnsupported("the connector has no action {!r}".format(wanted))
    if spec.get("lookup_style") == "query" and query_operation(operations):
        return query_operation(operations)       # a query is easy to write: preferred whenever the connector has one
    obj = re.sub(r"[^a-z0-9]+", " ", str(spec.get("object") or "").lower().replace("__c", "")).strip()
    # a lookup by the record's OWN id only (id, record_id, <record>_id): an `opportunity_id` on a Program is another
    # record's ID stored on it, which needs a search (2026-12-08 live, Airtable)
    own_id = ({"id", "recordid", norm(record_word(spec.get("object") or "", spec.get("name") or "")) + "id"}
              if spec.get("object") else {"id", "recordid"})
    only_id = all(norm(i.get("name")) in own_id or (not spec.get("object") and re.search(r"(^|_)id$", str(i.get("name") or "")))
                  for i in spec.get("inputs") or []) and bool(spec.get("inputs"))
    scored = []
    one = lambda word: word[:-1] if word.endswith("s") and not word.endswith("ss") else word
    obj_words = [one(w) for w in obj.split()]
    for name, title in operations:
        text = "{} {}".format(name.replace("_", " "), title)
        if NOT_READ_ONLY.search(text) or not READ_ONLY_WORDS.search(text):
            continue
        score = 2 if re.search(r"\b(search|find|query)\b", text, re.I) else 1
        if only_id and re.search(r"\b(by id|details|specific|get)\b", text, re.I):
            score += 2
        if obj and obj in text.lower():
            score += 2
        if obj_words:
            rest = [one(w) for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in TITLE_FILLER]
            if rest == obj_words:
                score += 3              # "Search Project" for a Project, not "Search Project Financials Budget"
        other = {one(w) for w in re.findall(r"[a-z0-9]+", title.lower())} - {one(w) for w in TITLE_GENERIC} - set(obj_words)
        if other:
            score -= 2                  # the title names something else ('Download attachment' for an Account)
        scored.append((score, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    if not scored:
        raise SkillUnsupported("no read-only action found")
    top = [name for score, name in scored if score == scored[0][0]]
    if len(top) > 1 and spec.get("project_action") in top:
        return spec["project_action"]       # a tie: the action the project's own recipes use for this object
    if len(top) > 1:
        # still a tie: the plainest one ('Search records' before 'Search records using SOQL query WHERE clause'), and
        # not one for custom records when this record is not a custom one. The test run after the build checks it.
        titles = dict(operations)
        obj_name = str(spec.get("object") or "")
        custom_obj = bool(re.search(r"__c$", obj_name) or re.match(r"custom(record|object)|custom_", obj_name, re.I)
                          or re.search(r"\bcustom\b", obj_name, re.I))           # 'customer' is not custom
        rank = lambda n: (0 if bool(re.search(r"\bcustom\b", titles.get(n, ""), re.I)) == custom_obj
                          or (custom_obj and obj_name.endswith("__c")) else 1,      # Salesforce __c: any object action
                          len(re.findall(r"[a-z0-9]+", titles.get(n, "").lower())))
        ranked = sorted(top, key=rank)
        if rank(ranked[0]) != rank(ranked[1]):
            return ranked[0]
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        raise SkillUnsupported("{} actions fit equally well ({}, {}...): the plan should name one".format(
            len([s for s in scored if s[0] == scored[0][0]]), scored[0][1], scored[1][1]))
    return scored[0][1]


def parse_schema(text):
    """{field: {"label", "control"}} for the fields of a get_input_schema answer (YAML): the top-level ones, and one
    level of an object's `properties` as "parent.child" (2026-12-08 live: Airtable's search columns sit under
    search_fields, keyed by field ID with the column name as label)."""
    block = str(text or "")
    if "```yaml" in block:
        block = block.split("```yaml", 1)[1].split("```", 1)[0]
    fields, current, top_name, in_props = {}, None, None, False
    for line in block.splitlines():
        top = re.match(r"^([^\s#][^:]*):\s*$", line)
        if top:
            top_name = current = top.group(1).strip().strip("'\"")
            fields[current] = {"label": "", "control": "", "type": ""}
            in_props = False
            continue
        if top_name and re.match(r"^  properties:\s*$", line):
            in_props, current = True, None
            continue
        if in_props:
            child = re.match(r"^    ([^\s#][^:]*):\s*$", line)
            if child:
                current = "{}.{}".format(top_name, child.group(1).strip().strip("'\""))
                fields[current] = {"label": "", "control": "", "type": ""}
                continue
            if re.match(r"^  \S", line):              # back to the parent's own settings
                in_props, current = False, top_name
        if current:
            label = re.match(r"^\s+label:\s*(.*)$", line)
            control = re.match(r"^\s+control_type:\s*(\S+)", line)
            kind = re.match(r"^\s+type:\s*(\S+)", line)
            if kind and not fields[current]["type"]:
                fields[current]["type"] = kind.group(1)
            if label and not fields[current]["label"]:
                fields[current]["label"] = label.group(1).strip().strip("'\"")
            if control and not fields[current]["control"]:
                fields[current]["control"] = control.group(1)
    return fields


def read_schema(mcp, step, tick=lambda where: None):
    """Every top-level field of a step's input schema, across pages."""
    fields, page = {}, 1
    while True:
        text = mcp.call("recipe_builder_get_input_schema", step=step, fields_filter="all", limit=200, page=page)
        fields.update(parse_schema(text))
        last = re.search(r"\(page \d+/(\d+)", text)
        if not last or page >= int(last.group(1)) or page >= 30:
            return fields
        page += 1
        tick("reading the input schema")


PILL_LINE = re.compile(r"^\s*-\s*(\S.*?\])\s+—\s+(.*)$")
PILL_TYPE = re.compile(r"\s*\(type:\s*\"?([^\")]*)\"?\)\s*$")


def parse_pills(text):
    """[(path, label, type)] and the page numbers from a get_datapills answer. A pill's line is
    `- <path> — <label>: <description> (type: "x")`; a long description runs over several lines and the type is then
    at the end of the last one, and some pills have no type at all (2026-12-08: 28 of 465 Salesforce Quote fields,
    Start Date among them, were missed): the type is looked for up to the next pill, else it is "string"."""
    pills, current = [], None
    for line in str(text or "").splitlines():
        match = PILL_LINE.match(line)
        if match:
            if current:
                pills.append(tuple(current))
            label, kind = match.group(2), PILL_TYPE.search(match.group(2))
            current = [match.group(1), PILL_TYPE.sub("", label).strip(), kind.group(1) if kind else "string"]
            if kind:
                pills.append(tuple(current))
                current = None
        elif current is not None:
            if not line.strip() or line.lstrip().startswith(("#", "(page", "```")):
                pills.append(tuple(current))          # the pill ends: no type was given
                current = None
            else:
                kind = PILL_TYPE.search(line)
                if kind:                              # the end of a long description: its type
                    current[2] = kind.group(1)
                    pills.append(tuple(current))
                    current = None
    if current:
        pills.append(tuple(current))
    page = re.search(r"\(page (\d+)/(\d+)", str(text or ""))
    return pills, (int(page.group(1)), int(page.group(2))) if page else (1, 1)


def norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


STOP_WORDS = {"the", "of", "or", "a", "an", "and", "to", "for"}
OVERLAP_NOISE = {"id", "key", "number", "value", "by", "search", "field"}


def words(text):
    """Lower-case words of a field name or label ('IssueKey', 'Issue ID or key' -> issue, key, id)."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text or ""))
    return {w for w in re.findall(r"[a-z0-9]+", spaced.lower()) if w not in STOP_WORDS}


def ranked_fields(fields, inputs, spec, limit=150):
    """["path (label)"] of a lookup's input fields for the AI repair, the ones that share a word with the skill's
    inputs or description first (a connector can have hundreds: Airtable lists every column)."""
    wanted = set()
    for item in inputs or []:
        wanted |= words(item.get("name")) | words(item.get("description") or item.get("example") or "")
    wanted -= OVERLAP_NOISE | STOP_WORDS
    project = set((spec or {}).get("project_filters") or [])
    def rank(item):
        path, info = item
        shared = len(wanted & (words(path.split(".")[-1]) | words((info or {}).get("label"))))
        return (0 if path in project else 1, -shared, path.count("."), path)
    return ["{} ({})".format(k, (v or {}).get("label") or "") for k, v in sorted(fields.items(), key=rank)][:limit]


def match_field(name, fields, obj=""):
    """The lookup step's field for a skill input: the same name (ignoring case and punctuation), the same label,
    the record's own id for an input called `id` or `<object>_id` (an `account_id` on a Contact is NOT the
    Contact's id: the plan has to say which field it filters on), or the ONE field whose name or label holds
    every word of the input (`issue_key` -> 'Issue ID or key'). Two candidates = no match. Failing all that, the
    same again without the record's own name in front (`quote_name` on a Quote -> Name). "" = none."""
    for candidate in fields:
        if norm(candidate) == norm(name):
            return candidate
    for candidate, info in fields.items():
        if info.get("label") and norm(info["label"]) == norm(name):
            return candidate
    own = norm(re.sub(r"__c$", "", str(obj or "")).split("__")[-1])        # SBQQ__Quote__c -> Quote
    if norm(name) == "id" or (own and norm(name) == own + "id"):
        ids = [c for c, info in fields.items() if norm(c) in RECORD_ID_NORMAL or norm(info.get("label")) in RECORD_ID_NORMAL]
        if len(ids) == 1:
            return ids[0]
    want = words(name)
    if want:
        # the field's name or label holds every word of the input, and nothing else that means something:
        # 'issue_key' -> 'Issue ID or key', but 'name' is not 'Sort by name' and 'id' is not 'Account ID'
        hits = [c for c, info in fields.items()
                if any(want <= w and not (w - want - OVERLAP_NOISE) for w in (words(c), words(info.get("label"))))]
        if len(hits) == 1:
            return hits[0]
    # The record's own name in front of the input says nothing about the field: `quote_name` on a Quote is its
    # `name`, `account_status` on an Account its `status` (the plan names inputs that way). Only the record's
    # own name is dropped: `account_name` on a Quote stays unmatched (it is the Account's name).
    own_words = words(re.sub(r"__c$", "", str(obj or "")).split("__")[-1])
    if own_words and want and own_words < want:
        rest = "_".join(w for w in re.findall(r"[a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name)).lower())
                        if w not in own_words)
        if rest:
            return match_field(rest, fields)
    return ""


def match_pill(name, pills):
    """The datapill that carries a returned field. Its last path key is the field (Salesforce) or its
    label is (data tables key columns by id and show the column's name as the label). An exact match
    wins over a looser one, then the shallowest path (the first record of a list, not a nested one)."""
    best = None
    for path, label, kind in pills:
        keys = re.findall(r"\['([^']+)'\]", path)
        if not keys or re.search(r"\['[^']+'\]\[\d+\]\['[^']+'\]\['[^']+'\]\[\d+\]", path):
            continue
        if keys[-1] == name:
            quality = 0
        elif label.strip() == name:
            quality = 1
        elif norm(keys[-1]) == norm(name) or norm(label) == norm(name):
            quality = 2
        else:
            continue
        rank = (quality, len(keys))
        if best is None or rank < best[0]:
            best = (rank, path, kind)
    return (best[1], best[2]) if best else (None, "")


PILL_TYPES = {"integer": ("integer", "integer"), "number": ("number", "number"), "boolean": ("boolean", "checkbox"),
              "string": ("string", "text")}
PLAIN_MODES = {"integer": "integer", "number": "number", "checkbox": "boolean"}


INPUT_REF = re.compile(r"^\{input:([A-Za-z][A-Za-z0-9_]*)\}$")


def payload_value(value, input_names):
    """(value, mode) for one setting the plan gives, in the form set_input_field takes. A string
    `{input:name}` is the skill's own input (a datapill); anything else is a fixed value. Objects and
    lists keep their shape, with a mode for each part. Raises SkillUnsupported for a reference to an
    input the skill does not have."""
    if isinstance(value, dict):
        parts = {k: payload_value(v, input_names) for k, v in value.items()}
        return {k: p[0] for k, p in parts.items()}, {k: p[1] for k, p in parts.items()}
    if isinstance(value, list):
        if not value:
            raise SkillUnsupported("the plan gives an empty list")
        parts = [payload_value(v, input_names) for v in value]
        if any(p[1] != parts[0][1] for p in parts):
            raise SkillUnsupported("the plan's list mixes fixed values and inputs in the same place: one mode "
                                   "cannot describe it")
        return [p[0] for p in parts], [parts[0][1]]
    if value is None:
        raise SkillUnsupported("the plan gives an empty value for a setting")
    if isinstance(value, bool):
        return value, "boolean"
    if isinstance(value, int):
        return value, "integer"
    if isinstance(value, float):
        return value, "number"
    text = str(value)
    if "{input:" in text and not INPUT_REF.match(text):
        raise SkillUnsupported("the plan puts an input inside a longer text ({}): an input has to be a whole value".format(
            _text(text, 60)))
    ref = INPUT_REF.match(text)
    if ref:
        if ref.group(1) not in input_names:
            raise SkillUnsupported("the plan refers to input {} which the skill does not have".format(ref.group(1)))
        return "start_workflow_1['parameters']['{}']".format(ref.group(1)), "datapill"
    return text, "plaintext"


def resolve_option(mcp, step, path, wanted):
    """The option id of a picklist for the value the plan gave: the id itself, or its one matching label."""
    reply = mcp.call("recipe_builder_get_picklist", step=step, field_path=path, keywords=[str(wanted)], limit=50)
    options = re.findall(r"^\s*-\s*id:\s*'?([^'\n]+?)'?\s*\n\s*label:\s*(.*)$", reply, re.M)
    exact = [i for i, label in options if i == str(wanted) or label.strip().lower() == str(wanted).strip().lower()]
    if len(set(exact)) == 1:
        return exact[0]
    raise SkillUnsupported("{} has {} options matching {!r}".format(path, len(set(exact)), wanted))


def looks_secret(text, squash=True):
    """True for a name that looks like a credential, whatever the spaces or dashes: 'Private-Key', 'Pass word'.
    `squash=False` (for prose, a description) does not run words together, so 'Region to Kentucky' is not 'token'."""
    return bool(SECRET_NAME.search(str(text or "")) or (squash and SECRET_NAME.search(re.sub(r"[^A-Za-z0-9]+", "", str(text or "")))))


SECRET_NAME = re.compile(r"passw|passcode|secret|token|api[ _]?key|private[ _]?key|credential|auth[ _]?key|"
                         r"\bssn\b|social[ _]?security", re.I)
RECORD_ID_NORMAL = ("id", "recordid", "internalid", "sysid", "uuid", "guid")


def find_record_id(pills, wanted="", obj=""):
    """The datapill of the looked-up record's own ID, to test for 'found'. The plan may name it
    (`found_field`). Otherwise, best first: a field called Id / ID / sys_id ...; the object's own id ('Project
    Id' on a Project: the label or the key, spaces and case ignored); a field labelled 'Record ID'. Nothing
    else is trusted: any other field can be empty on a record that exists. None = not there."""
    if wanted:
        path, kind = match_pill(wanted, pills)
        return path
    own = norm(re.sub(r"__c$", "", str(obj or "")).split("__")[-1]) + "id" if obj else ""
    best = None
    for path, label, _kind in pills:
        keys = re.findall(r"\['([^']+)'\]", path)
        if not keys or len(keys) > 3 or re.search(r"\.(size|current_index)", path):
            continue
        last, shown = norm(keys[-1]), norm(label)
        if keys[-1] in ("Id", "id", "ID") or last in RECORD_ID_NORMAL:
            quality = 0
        elif own and (last == own or shown == own):
            quality = 1
        elif shown in RECORD_ID_NORMAL:
            quality = 2
        else:
            continue
        rank = (quality, len(keys))
        if best is None or rank < best[0]:
            best = (rank, path)
    return best[1] if best else None


def read_pills(mcp, for_step, source, tick=lambda where: None, max_pages=12):
    """Every datapill the lookup step returns. The first page says how many pages there are; the rest are
    independent, so they are read at the same time (a big connector has a dozen: one after another is 18 s)."""
    ask = lambda page: mcp.call("recipe_builder_get_datapills", for_step=for_step, source_steps=[source], limit=100, page=page)
    pills, (_current, last) = parse_pills(ask(1))
    rest = list(range(2, min(last, max_pages) + 1))
    if rest:
        tick("reading the datapills")
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(rest))) as pool:
                replies = list(pool.map(ask, rest))         # in page order
        except (RuntimeError, OSError):                     # no threads here: one page after another
            replies = []
            for page in rest:
                replies.append(ask(page))
                tick("reading the datapills")
        for reply in replies:
            pills += parse_pills(reply)[0]
    return pills


def result_key(name, taken):
    """The name a returned field gets in the skill's result: the field's own name when it is a plain
    identifier, else a snake_case one ('Company Name' -> company_name). "" when it would clash."""
    key = name if re.match(r"^[A-Za-z][A-Za-z0-9_]*$", name) else re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()
    return key if key and key[0].isalpha() and key.lower() not in ("found", "message") and key not in taken else ""


SYSTEM_OBJECT_SUFFIX = re.compile(r"__(?:history|share|feed|changeevent|tag|mdt|e|b|x)$|History$|Share$|Feed$", re.I)


def close_objects(options, obj):
    """The options that hold all the words of `obj` (Interest__c -> Program_Interest__c), system objects left out."""
    want = words(re.sub(r"__c$", "", str(obj or ""))) - STOP_WORDS
    if not want:
        return []
    return [o for o in options if want <= (words(o[0]) | words(o[1])) and not SYSTEM_OBJECT_SUFFIX.search(str(o[0]))]


def picklist_options(mcp, step, path, keywords=None):
    """[(id, label)] of a select field, as the MCP lists them (optionally only those matching the keywords)."""
    args = {"keywords": [str(k) for k in keywords]} if keywords else {}
    reply = mcp.call("recipe_builder_get_picklist", step=step, field_path=path, limit=50, **args)
    return re.findall(r"^\s*-\s*id:\s*'?([^'\n]+?)'?\s*\n\s*label:\s*(.*)$", reply, re.M)


def plain_inputs(raw):
    """The plan's inputs with plain-word names. A name already like `account_id` stays as it is. A human name
    ('quote number', 'quote ID', 'Opportunity Id') becomes snake_case (`quote_number`, `quote_id`), because the
    trigger field and its datapill need a plain word. The words still match the lookup's field by words, and the
    description falls back to the plan's `example`. [] when any input cannot be made a plain word, is empty, or two
    inputs end up with the same name."""
    out, seen = [], set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            return []
        name = str(item.get("name") or "").strip()
        if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", name):
            name = re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", re.sub(
                r"([a-z0-9])([A-Z])", r"\1_\2", name).lower())).strip("_")[:40]
            if not re.match(r"^[a-z][a-z0-9_]*$", name):
                return []
        if name.lower() in seen:
            return []
        seen.add(name.lower())
        entry = dict(item, name=name)
        if not str(entry.get("description") or "").strip() and str(item.get("example") or "").strip():
            entry["description"] = str(item["example"])
        out.append(entry)
    return out


def build_skill(mcp, spec, genie_name, folder_id, connections=None, clock=None, budget=SKILL_TIME_BUDGET,
                existing_recipe=None, checkpoint=None, yield_after=None, shape="old", verify=None, returns_mode="fields",
                facts=None, lookup_style="search"):
    """Build one lookup skill through the MCP, or raise SkillUnsupported / SkillFailed.
    Returns {"recipe_id", "handle", "save_status", "summary", "left_out"}.

    It works in five stages (1 operation + skill + inputs, 2 connection + guard + lookup step, 3 configure the
    lookup, 4 returned fields + result branches, 5 checks + push). With `yield_after` (seconds), when a stage
    ends after that long it returns {"continue": True, "checkpoint": {...}} instead; calling again with that
    checkpoint carries on from the next stage in the same MCP session (a Workato Python step lives 90 seconds,
    a big connector needs more). The checkpoint is small: stage, action, recipe_id, handle, field count.

    The shape is always the same: trigger -> if any input is given -> lookup -> if the record is there:
    return it, else: return not found; if no input is given: return not found. What belongs to the
    connector is read from the MCP, never typed here: the operation (list_connector_operations), its input
    fields (get_input_schema) and the datapills it returns (get_datapills). The tool's own 'Inconsistencies
    detected' list must be empty before the push.
    Steps: 1 trigger, 2 if given, 3 lookup, 4 if found, 5 return, 6 else, 7 return none, 8 else, 9 return ask.
    shape "simple" (see SKILL_SHAPES): 1 trigger, 2 if given, 3 lookup, 4 return (found worked out by a formula),
    5 else, 6 return ask; and the record's own ID is added as an input when the plan has none. A checkpoint keeps
    the shape it was started with. verify(mcp, recipe_id, {input: field it filters on}), when given, runs after the
    push (in a call of its own when the push ends late) and its answer comes back as "tested". returns_mode "record":
    the skill returns found, message and `response`, the whole record as JSON (see SKILL_RETURNS). `facts` (a dict),
    when given, is filled with what the connector showed on the way (its read actions, the action tried, its input
    fields, its outputs): if the build fails, the AI repair gets them (see SKILL_REPAIR)."""
    clock = clock or time.time
    started = clock()
    ck = dict(checkpoint or {})
    facts = facts if facts is not None else {}
    if ck.get("action"):
        facts["action"] = ck["action"]
    shape = ck.get("shape") or (shape if not ck.get("stage") else "old")     # a build keeps the shape it began with
    ck["shape"] = shape
    def layout():
        """The step numbers: a query lookup has one more step, the one that works out its filter, in front of it."""
        guard, var = 2, (3 if ck.get("query_mode") else None)
        look = 4 if var else 3
        if shape == "simple":
            return guard, var, look, None, look + 1, None, None, look + 2, look + 3
        return guard, var, look, look + 1, look + 2, look + 3, look + 4, look + 5, look + 6
    GUARD, VAR, LOOK, FOUND_IF, FOUND_RET, FOUND_ELSE, NONE_RET, GUARD_ELSE, ASK_RET = layout()

    def tick(where):
        if clock() - started > budget:
            raise SkillFailed("out of time ({}s) at {}".format(int(budget), where))

    def stage_end(where):
        """End of a stage: when stages can yield, a finished stage hands over instead of failing the clock."""
        if yield_after is None:
            tick(where)

    connector = str(spec.get("connector") or spec.get("connection_provider") or "").strip()
    if not re.match(r"^[a-z0-9_]+$", connector):
        raise SkillUnsupported("the plan names no connector")
    inputs = plain_inputs(spec.get("inputs"))
    if not inputs:
        raise SkillUnsupported("the plan has no inputs, or an input with a name that is not a plain word")
    own = record_word(spec.get("object"), spec.get("name"))
    if shape == "simple" and own and connector not in NO_CONNECTION_APPS and len(inputs) < 3 \
            and not any(norm(i["name"]) in ("id", norm(own) + "id") for i in inputs) \
            and own + "_id" not in (ck.get("dropped") or []) and re.match(r"^[a-z][a-z0-9_]*$", own + "_id"):
        # the record's own ID: a key every record has, so the skill takes it even when the plan forgot it
        inputs.append({"name": own + "_id", "auto": True,
                       "description": "The {}'s record ID".format(own.replace("_", " "))})
    left_out, returns = [], []
    for item in spec.get("returns") or []:
        name = str(item.get("name") or "").strip()
        if not re.match(r"^[A-Za-z][A-Za-z0-9_ .\-]{0,59}$", name) or name.lower() in ("found", "message") \
                or looks_secret(name) or looks_secret(str(item.get("description") or "")[:80], squash=False):
            left_out.append(name or "?")      # not a plain name, would overwrite the status, or looks like a secret
        elif name not in returns:
            returns.append(name)
    if not returns and returns_mode != "record":
        raise SkillUnsupported("the plan has no fields to return that can be returned")
    lookup = spec.get("lookup") or {}
    stage = int(ck.get("stage") or 0)
    action, recipe_id, handle = ck.get("action"), ck.get("recipe_id"), ck.get("handle")
    lone_required = len(inputs) == 1 and bool(inputs[0].get("required"))
    def declare(types):
        params = [{"name": i["name"], "type": types.get(i["name"], "string"), "optional": not lone_required,
                   "control_type": {"integer": "integer", "number": "number"}.get(types.get(i["name"]), "text"),
                   "hint": " ".join(str(i.get("description") or "").split())[:200]} for i in inputs]
        bad = [i for i in inconsistencies(mcp.call("recipe_builder_set_input_field", step=1, fields=[
            {"path": "parameters_schema_json", "value": json.dumps(params), "mode": "json"}])) if i[0] == 1]
        if bad:
            raise SkillFailed("the trigger's inputs were refused: " + bad[0][2][:150])
    pill = lambda name: "start_workflow_1['parameters']['{}']".format(name)

    if stage < 1:
        ops = parse_operations(mcp.call("recipe_builder_list_connector_operations", connectors=[connector],
                                        limit=100))["actions"]
        for page in range(2, 6):                       # connectors list their actions over several pages
            if str(lookup.get("action") or spec.get("action") or "") in {n for n, _ in ops} or len(ops) >= 400:
                break
            more = parse_operations(mcp.call("recipe_builder_list_connector_operations", connectors=[connector],
                                             limit=100, page=page))["actions"]
            if not more:
                break
            ops += more
        facts["actions"] = ["{}: {}".format(n, t) for n, t in ops
                            if READ_ONLY_WORDS.search("{} {}".format(n.replace("_", " "), t))
                            and not NOT_READ_ONLY.search("{} {}".format(n.replace("_", " "), t))][:60]
        action = choose_operation(ops, dict(spec, action=lookup.get("action") or spec.get("action"), lookup_style=lookup_style))
        facts["action"] = action
        if any(n == action and is_where_query_op(n, t) for n, t in ops):
            ck["query_mode"] = True                          # built on a query (kept only when set: the checkpoint stays tiny)
            GUARD, VAR, LOOK, FOUND_IF, FOUND_RET, FOUND_ELSE, NONE_RET, GUARD_ELSE, ASK_RET = layout()
        stage_end("choosing the operation")

        # 1. the skill and its trigger inputs (a datapill can only point at an input the trigger declares)
        if existing_recipe:
            mcp.call("recipe_builder_pull", recipe_id=int(existing_recipe))
            recipe_id, handle = int(existing_recipe), str(spec.get("handle") or "")
        else:
            text = mcp.call("recipe_builder_init_skill", name=_text(
                "{} \u00b7 {}".format(genie_name or "", spec.get("name") or "Lookup"), 120), folder_id=str(folder_id),
                description=_text(" ".join(str(spec.get("description") or "").split()), 400))
            recipe_id = int((re.search(r"Recipe ID:\s*(\d+)", text) or [0, 0])[1] or 0)
            handle = (re.search(r"Skill handle:\s*(skl-\S+)", text) or ["", ""])[1]
            if not recipe_id or not handle:
                raise SkillFailed("init_skill did not return a recipe ID and a skill handle: " + text[:150])
        declare({})
        ck.update(action=action, recipe_id=recipe_id, handle=handle)
        ck["stage"] = 1
        if yield_after is not None and clock() - started > yield_after:
            return {"continue": True, "checkpoint": ck}

    if stage < 2:
        # 2. the connection, the guard (an empty call must not run an empty search) and the lookup step
        chosen = (connections or {}).get(connector) or (connections or {}).get(
            str(spec.get("connection_provider") or "")) or {}
        connection_id = chosen.get("id") if isinstance(chosen, dict) else chosen
        if not connection_id:
            listing = mcp.call("recipe_builder_list_connections", providers=[connector])
            body = re.search(r"```json\s*(\[.*?\])\s*```", listing, re.S)
            listed = json.loads(body.group(1)) if body else []
            active = [c for c in listed if c.get("status") == "active"]
            if listed and not active:
                raise SkillUnsupported("{} has connections but none is active".format(connector))
            if len(active) > 1:
                raise SkillUnsupported("{} active {} connections and the console did not say which to use".format(
                    len(active), connector))
            connection_id = active[0]["id"] if active else None     # none listed: a connector with no connection
        if connection_id:
            listing = mcp.call("recipe_builder_list_connections", providers=[connector])
            body = re.search(r"```json\s*(\[.*?\])\s*```", listing, re.S)
            mine = [c for c in (json.loads(body.group(1)) if body else []) if str(c.get("id")) == str(connection_id)]
            if mine and str(mine[0].get("status") or "active") != "active":
                raise SkillUnsupported("the {} connection '{}' is {} in Workato: reconnect it, or pick another one".format(
                    connector, mine[0].get("name") or connection_id, mine[0].get("status")))
            mcp.call("recipe_builder_select_connections", connections={connector: int(connection_id)})
        mcp.call("recipe_builder_add_step", type="if", position=GUARD, parent=1, comment="At least one input was given")
        mcp.call("recipe_builder_set_condition", step=GUARD, operand="or",
                 conditions=[{"lhs": pill(i["name"]), "operand": "present"} for i in inputs])
        if VAR:                                              # a query: its filter is worked out in a step of its own
            mcp.call("recipe_builder_add_step", type="action", position=VAR, parent=GUARD, connector="workato_variable",
                     action="declare_variable", comment="The filter of the query, from the inputs that were given")
            mcp.call("recipe_builder_set_input_field", step=VAR, fields=[
                {"path": "name", "value": "where_clause", "mode": "plaintext"},
                {"path": "type", "value": "string", "mode": "plaintext"}])
        mcp.call("recipe_builder_add_step", type="action", position=LOOK, parent=GUARD, connector=connector,
                 action=action, comment="Look up the record the skill was asked about")
        stage_end("adding the lookup")

        ck["stage"] = 2
        if yield_after is not None and clock() - started > yield_after:
            return {"continue": True, "checkpoint": ck}

    if stage < 3:
        # 3. the lookup's fields: fixed values from the plan, the skill's inputs, then whatever it still requires
        fields = read_schema(mcp, LOOK, tick)
        facts["input_fields"] = ranked_fields(fields, inputs, spec)
        fixed = dict(lookup.get("fields") or {})
        if spec.get("object_field") and spec.get("object"):
            fixed.setdefault(spec["object_field"], spec["object"])
        names = {i["name"] for i in inputs}

        def put(path, value, datapill=False, raw=False):
            control = (fields.get(path) or {}).get("control", "")
            if datapill:
                value, mode = value, "datapill"
            elif raw:
                mode = "plaintext"
            else:
                value, mode = payload_value(value, names)
                if control == "select" and mode == "plaintext":
                    value = resolve_option(mcp, LOOK, path, value)
                elif control in PLAIN_MODES and mode == "plaintext":
                    mode = PLAIN_MODES[control]
            reply = mcp.call("recipe_builder_set_input_field", step=LOOK, fields=[{"path": path, "value": value, "mode": mode}])
            return [i for i in inconsistencies(reply) if i[0] == LOOK and i[1] != "MissingRequiredField"]

        for path, value in fixed.items():                    # first: fixed values reveal the object's own fields
            bad = put(path, value)
            if bad:
                raise SkillUnsupported("the plan's value for {} was refused: {}".format(path, bad[0][2][:120]))
            fields.clear()
            fields.update(read_schema(mcp, LOOK, tick))
        mapped, referenced = {}, set(re.findall(r"\{input:([A-Za-z0-9_]+)\}", json.dumps(fixed)))
        chosen_obj = ""                                      # the object the picker really took (the plan's may differ)
        query_mapped = {}

        def project_key():
            """The project's own search key for this record: when exactly one input has no field and the project's
            searches on this record filter on exactly one field that this action has, that input filters on it."""
            filters = [f for f in (spec.get("project_filters") or []) if f in fields]
            loose = [i for i in inputs if i["name"] not in referenced and not i.get("auto")
                     and not str(i.get("field") or "").strip() and not match_field(i["name"], fields, spec.get("object"))]
            if len(filters) == 1 and len(loose) == 1:
                loose[0]["field"] = filters[0]

        def inputs_map():
            project_key()
            for item in inputs:
                if item["name"] in referenced or item.get("auto") or ck.get("query_mode"):
                    continue
                target = str(item.get("field") or "").strip()
                if not (target in fields if target else match_field(item["name"], fields, spec.get("object"))):
                    return False
            return True
        # A required dropdown the plan did not fill. It is only safe to choose for the plan when it is what decides
        # which fields exist (Rocketlane's 'Search By'): the inputs do not map yet, and one option makes them map.
        # A dropdown that merely narrows the search (a base, a match type, a status) is never guessed.
        for _round in range(3):
            gates = [m[3] for m in inconsistencies(mcp.call("recipe_builder_show"))
                     if m[0] == LOOK and m[1] == "MissingRequiredField" and m[3] not in fixed
                     and (fields.get(m[3]) or {}).get("control") == "select"]
            if not gates:
                break
            gate, said = gates[0], [norm(i["name"]) for i in inputs if i["name"] not in referenced]
            obj = str(spec.get("object") or "")
            if obj and re.search(r"(sobject|object|table|record_?type|resource|entity)", gate, re.I):
                # the dropdown that picks the object or table: exactly the plan's object, or nothing
                exact = {o[0] for o in picklist_options(mcp, LOOK, gate, [obj]) if norm(obj) in (norm(o[0]), norm(o[1]))}
                if not exact:
                    # 2026-12-08 live: the plan said Interest__c, the org has Program_Interest__c. Close options (they hold
                    # the object's words, system ones aside); one that the project's own recipes use is the one.
                    near = close_objects(picklist_options(mcp, LOOK, gate, sorted(words(re.sub(r"__c$", "", obj)))[:2] or [obj]), obj)
                    used = {n.lower() for n in spec.get("project_objects") or []}
                    chosen_near = [o for o in near if o[0].lower() in used]
                    facts["object_candidates"] = ["{} ({})".format(o[0], o[1]) for o in near][:12]
                    if len(chosen_near) == 1:
                        exact = {chosen_near[0][0]}
                    elif near:
                        raise SkillUnsupported("{!r} is not an option of {!r}; close ones: {}: the plan has to name the one".format(
                            obj, gate, ", ".join(facts["object_candidates"][:6])))
                if len(exact) != 1:
                    if not picklist_options(mcp, LOOK, gate):
                        raise SkillUnsupported("the dropdown {!r} lists no options at all (does the connection work?): the plan can "
                                               "name it in lookup.fields".format(gate))
                    raise SkillUnsupported("{} options of {!r} are called {!r}: the plan has to name the one (lookup.fields)".format(
                        len(exact), gate, obj))
                chosen_obj = next(iter(exact))
                if put(gate, chosen_obj, raw=True):
                    raise SkillUnsupported("{} refused {!r} for {!r}".format(action, obj, gate))
                fields.clear()
                fields.update(read_schema(mcp, LOOK, tick))
                facts["input_fields"] = ranked_fields(fields, inputs, spec)
                if not inputs_map():
                    raise SkillUnsupported("an input matches no field of {} {!r}: the plan has to say which field it filters on".format(
                        gate.replace("_", " "), obj))
                continue
            project_value = (spec.get("project_settings") or {}).get(gate)
            if project_value not in (None, "") and not put(gate, project_value):
                # the project's own recipes always give this setting the same value on this record (2026-12-08 live:
                # Airtable's base_id): that is the project's choice, not a guess
                fields.clear()
                fields.update(read_schema(mcp, LOOK, tick))
                facts["input_fields"] = ranked_fields(fields, inputs, spec)
                fixed[gate] = project_value
                continue
            if inputs_map():
                raise SkillUnsupported("{} requires {!r}, which the plan does not give (the inputs map without it, so it is "
                                       "not a choice Python can make for you)".format(action, gate))
            named = [o for o in picklist_options(mcp, LOOK, gate) if norm(o[0]) and any(norm(o[0]) in w for w in said)]
            ranked = sorted(named, key=lambda o: -max(len(norm(o[0])) for w in said if norm(o[0]) in w))   # only options named like an input
            chosen = None
            for option_id, _label in ranked[:6]:
                if put(gate, option_id, raw=True):
                    continue
                fields.clear()
                fields.update(read_schema(mcp, LOOK, tick))
                if inputs_map():
                    chosen = option_id
                    break
            if not chosen:
                raise SkillUnsupported("no option of {!r} gives a field for every input of the skill: the plan can name one in "
                                       "lookup.fields".format(gate))
            tick("choosing {}".format(gate))
        facts["input_fields"] = ranked_fields(fields, inputs, spec)
        project_key()
        dropped = []
        if ck.get("query_mode"):
            # The lookup is a query: the object's own fields come from the connector's structured search (a step added
            # for a moment and removed), the filter is written here from the inputs that were given.
            dictionary = {}
            try:
                structured = choose_operation([(n, t) for n, t in read_operations(mcp, connector) if not is_where_query_op(n, t)],
                                              dict(spec, action=None, lookup_style="search"))
            except SkillUnsupported:
                structured = ""
            if structured:
                tmp = LOOK + 1
                mcp.call("recipe_builder_add_step", type="action", position=tmp, parent=GUARD, connector=connector,
                         action=structured, comment="the object's fields (removed again)")
                side = read_schema(mcp, tmp, tick)
                obj_name = chosen_obj or str(spec.get("object") or "")
                gate = next((k for k, v in side.items() if (v or {}).get("control") == "select"
                             and re.search(r"(sobject|object|table|record_?type|resource|entity)", k, re.I)), "")
                if gate and obj_name:
                    exact = {o[0] for o in picklist_options(mcp, tmp, gate, [obj_name]) if norm(obj_name) in (norm(o[0]), norm(o[1]))}
                    if len(exact) == 1:
                        mcp.call("recipe_builder_set_input_field", step=tmp, fields=[
                            {"path": gate, "value": next(iter(exact)), "mode": "plaintext"}])
                        side = read_schema(mcp, tmp, tick)
                dictionary = object_fields(side)
                mcp.call("recipe_builder_remove_step", position=tmp)
            for item in inputs:                               # a field the plan names is known even without a list
                if str(item.get("field") or "").strip() and item["field"] not in dictionary:
                    dictionary[item["field"]] = {"label": "", "type": "string", "control": "text"}
            facts["object_fields"] = list(dictionary)[:150]
            parts, q_dropped = query_parts([i for i in inputs if i["name"] not in referenced], dictionary, chosen_obj or spec.get("object"))
            if not parts:
                raise SkillUnsupported("no input of the skill matches a field of {!r} to filter the query on".format(spec.get("object")))
            query_field = next((k for k, v in fields.items() if (v or {}).get("control") == "code" or k in ("query", "where", "condition")), "query")
            mcp.call("recipe_builder_get_input_schema", step=VAR, limit=5)          # a new step's fields load on first read
            bad = [i for i in inconsistencies(mcp.call("recipe_builder_set_input_field", step=VAR, fields=[
                {"path": "value", "value": query_formula(parts, pill), "mode": "ruby"}])) if i[0] == VAR]
            bad += [i for i in inconsistencies(mcp.call("recipe_builder_set_input_field", step=LOOK, fields=[
                {"path": query_field, "value": "declare_variable_{}['value']".format(VAR), "mode": "datapill"}]))
                if i[0] == LOOK and i[1] != "MissingRequiredField"]
            if bad:
                raise SkillUnsupported("the query filter was refused: " + bad[0][2][:140])
            if "limit" in fields:
                put("limit", "1")
            for name, field, _op, _kind in parts:
                query_mapped[field] = name                    # lives in the filter formula only, not set on the step
            dropped += q_dropped
        for item in inputs:
            if item["name"] in referenced or ck.get("query_mode"):   # wired by the plan, or already in the query
                continue
            if item.get("auto"):                             # the record ID Python added: only if the lookup has one
                target = match_field(item["name"], fields, spec.get("object"))
                if not target or target in mapped or target in fixed:
                    dropped.append(item["name"])
                else:
                    mapped[target] = item["name"]
                continue
            target = str(item.get("field") or "").strip()
            if target and target not in fields:
                raise SkillUnsupported("the plan says input {} filters on {!r}, which {} does not have".format(
                    item["name"], target, action))
            target = target or match_field(item["name"], fields, spec.get("object"))
            if not target:
                raise SkillUnsupported("input {} matches no field of {}".format(item["name"], action))
            if target in mapped or target in fixed:
                raise SkillUnsupported("inputs {} and {} filter on the same field ({}): the plan has to separate them".format(
                    mapped.get(target) or "the plan's own setting", item["name"], target))
            mapped[target] = item["name"]
        for path, name in mapped.items():
            bad = put(path, pill(name), True)
            if bad:
                raise SkillUnsupported("input {} cannot be mapped to {}: {}".format(name, path, bad[0][2][:120]))
        if dropped:                                          # no record ID to filter on: the skill goes without it
            inputs[:] = [i for i in inputs if i["name"] not in dropped]
            ck["dropped"] = list(ck.get("dropped") or []) + dropped
            mcp.call("recipe_builder_set_condition", step=GUARD, operand="or",
                     conditions=[{"lhs": pill(i["name"]), "operand": "present"} for i in inputs])
        typed = {}
        for path, name in mapped.items():
            kind = (fields.get(path) or {}).get("type") or ""
            control = (fields.get(path) or {}).get("control") or ""
            if kind in ("integer", "number") or control in ("integer", "number"):
                typed[name] = "integer" if "integer" in (kind, control) else "number"
        if typed or dropped:
            declare(typed)                                   # a number field is given a number, not text
        for _round in range(4):                              # what the connector still requires
            missing = [i for i in inconsistencies(mcp.call("recipe_builder_show"))
                       if i[0] == LOOK and i[1] == "MissingRequiredField"]
            if not missing:
                break
            path = missing[0][3]
            value = {"limit": "1"}.get(path) or fixed.get(path) or (spec.get("project_settings") or {}).get(path) or (
                spec.get("object") if re.search(r"(sobject|object|table)", str(path), re.I) else None)
            if not value:
                raise SkillUnsupported("{} requires {!r}, which the plan does not give".format(action, path))
            put(path, value)
        stage_end("configuring the lookup")

        ck["mapped"] = {name: path for path, name in dict(mapped, **query_mapped).items()}      # what each input filters on, for the test
        ck["stage"] = 3
        if yield_after is not None and clock() - started > yield_after:
            return {"continue": True, "checkpoint": ck}

    if stage < 4:
        # 4. what the lookup returns, matched to the fields the plan wants (the `if` that will test it is
        # added first: datapills are listed for the step that uses them)
        if shape == "simple":                            # one return; found and message are worked out from the lookup
            mcp.call("recipe_builder_add_step", type="action", position=FOUND_RET, parent=GUARD, connector="workato_skill",
                     action="workflow_return_result", comment="Return what the lookup found")
            pills = read_pills(mcp, FOUND_RET, LOOK, tick)
        else:
            mcp.call("recipe_builder_add_step", type="if", position=FOUND_IF, parent=GUARD, comment="The record was found")
            pills = read_pills(mcp, FOUND_IF, LOOK, tick)
        facts["outputs"] = list(dict.fromkeys(
            (re.findall(r"\['([^']+)'\]", p[0]) or [""])[-1] for p in pills if not p[0].startswith("job_context")))[:200]
        key = find_record_id(pills, str(spec.get("found_field") or ""), spec.get("object") or "")
        if not key and not any(not p[0].startswith("job_context") and p[2] not in ("array", "object") for p in pills):
            # 2026-12-08 live (NetSuite REST, a lost connection): only Workato's job details, no field of the record
            raise SkillUnsupported("{} shows no output fields at all: its connection is probably not working".format(action))
        if not key:
            raise SkillUnsupported("{} returns no record ID to test for 'found'; the plan can name one in found_field".format(action))
        node, node_list = record_node(key) if returns_mode == "record" else ("", False)
        whole = record_formula(key, pills) if returns_mode == "record" and not node else ""
        node = node or ("whole" if whole else "")
        wiring, taken = [], set()
        for name in (returns if not node else []):
            path, kind = match_pill(name, pills)
            rkey = result_key(name, taken)
            if path and kind not in ("array", "object") and rkey:
                taken.add(rkey)
                wiring.append((rkey, path, kind))
            else:
                left_out.append(name)
        if not wiring and not node:
            raise SkillFailed("none of the fields to return is in the lookup's output")

        # 5. trigger result fields and the result branches
        results = [{"name": "found", "type": "boolean", "optional": True, "control_type": "checkbox"},
                   {"name": "message", "type": "string", "optional": True, "control_type": "text"}]
        for name, _path, kind in wiring:
            t, c = PILL_TYPES.get(kind, ("string", "text"))
            results.append({"name": name, "type": t, "optional": True, "control_type": c})
        if node:                                         # the whole record, as one JSON string
            results.append({"name": "response", "type": "string", "optional": True, "control_type": "text"})
        description = "Use when someone asks about a {}. {} Pass {}.".format(
            spec.get("object") or "record", " ".join(str(spec.get("description") or "").split()),
            "{}; one of them is enough".format(", ".join(i["name"] for i in inputs)) if len(inputs) > 1 else inputs[0]["name"])
        bad = [i for i in inconsistencies(mcp.call("recipe_builder_set_input_field", step=1, fields=[
            {"path": "description", "value": _text(description, 1200), "mode": "plaintext"},
            {"path": "result_schema_json", "value": json.dumps(results), "mode": "json"}])) if i[0] == 1]
        if bad:
            raise SkillFailed("the trigger was refused: " + bad[0][2][:150])
        if shape == "simple":
            found_values = {"found": 'ruby("bindings.id.present?", bindings={{"id": {}}})'.format(key),
                            "message": 'ruby("bindings.id.present? ? \'Found.\' : \'No record matched.\'", '
                                       'bindings={{"id": {}}})'.format(key)}
            found_modes = {"found": "ruby", "message": "ruby"}
        else:
            mcp.call("recipe_builder_set_condition", step=FOUND_IF, operand="and", conditions=[{"lhs": key, "operand": "present"}])
            mcp.call("recipe_builder_add_step", type="action", position=FOUND_RET, parent=FOUND_IF, connector="workato_skill",
                     action="workflow_return_result", comment="Return the record that was found")
            found_values = {"found": True, "message": "Found."}
            found_modes = {"found": "boolean", "message": "plaintext"}
        for name, path, _kind in wiring:
            found_values[name], found_modes[name] = path, "datapill"
        if node == "whole":                              # a get-by-ID: the record's top-level outputs, as one JSON
            found_values["response"], found_modes["response"] = whole, "ruby"
        elif node:
            pick = "bindings.record.first" if node_list else "bindings.record"
            found_values["response"] = 'ruby("bindings.record.present? ? {}.to_json : \'\'", ' \
                                       'bindings={{"record": {}}})'.format(pick, node)
            found_modes["response"] = "ruby"

        def give_result(step, values, modes):           # a new step's fields load on first read
            mcp.call("recipe_builder_get_input_schema", step=step, limit=5)
            bad = [i for i in inconsistencies(mcp.call("recipe_builder_set_input_field", step=step,
                   fields=[{"path": "result", "value": values, "mode": modes}])) if i[0] == step]
            if bad:
                raise SkillFailed("the result of step {} was refused: {}".format(step, bad[0][2][:150]))
        give_result(FOUND_RET, found_values, found_modes)
        if shape != "simple":
            mcp.call("recipe_builder_add_step", type="else", position=FOUND_ELSE, parent=FOUND_IF, comment="Nothing matched")
            mcp.call("recipe_builder_add_step", type="action", position=NONE_RET, parent=FOUND_ELSE, connector="workato_skill",
                     action="workflow_return_result", comment="Say nothing matched")
            give_result(NONE_RET, {"found": False, "message": "No record matched."}, {"found": "boolean", "message": "plaintext"})
        mcp.call("recipe_builder_add_step", type="else", position=GUARD_ELSE, parent=GUARD, comment="No input was given")
        mcp.call("recipe_builder_add_step", type="action", position=ASK_RET, parent=GUARD_ELSE, connector="workato_skill",
                 action="workflow_return_result", comment="Ask for an input")
        give_result(ASK_RET, {"found": False, "message": "Give one of: {}.".format(", ".join(i["name"] for i in inputs))},
                    {"found": "boolean", "message": "plaintext"})
        stage_end("building the branches")

        ck.update(fields=len(wiring), left_out=list(left_out), record=bool(node))
        ck["stage"] = 4
        if yield_after is not None and clock() - started > yield_after:
            return {"continue": True, "checkpoint": ck}

    if stage < 5:
        # 6. the tool's own checks, then push
        problems = inconsistencies(mcp.call("recipe_builder_show"))
        if problems:
            raise SkillFailed("the recipe has {} problem{}: {}".format(
                len(problems), "" if len(problems) == 1 else "s", "; ".join("step {} {}".format(p[0], p[2][:100]) for p in problems[:3])))
        pushed = mcp.call("recipe_builder_push")
        where = re.search(r"target[ _]system\W+(\w+)", pushed, re.I)
        save = where.group(1).upper() if where else ""
        if save not in ("PLATFORM", "DRAFT"):
            raise SkillFailed("the push did not say where the recipe was saved: " + " ".join(pushed.split())[:150])
        ck.update(stage=5, save=save)
        if verify is not None and yield_after is not None and clock() - started > yield_after:
            return {"continue": True, "checkpoint": ck}     # the test run gets a call of its own
    count, left_out = int(ck.get("fields") or 0), list(ck.get("left_out") or [])
    out = {"recipe_id": recipe_id, "handle": handle, "save_status": ck.get("save") or "",
           "summary": ("Built {} with {} (returns the whole record as JSON in `response`).".format(
               spec.get("name") or "the skill", action) if ck.get("record") else
               "Built {} with {} ({} field{} returned{}).".format(
               spec.get("name") or "the skill", action, count, "" if count == 1 else "s",
               ", left out: " + ", ".join(left_out[:8]) if left_out else "")),
           "left_out": left_out}
    if verify is not None and recipe_id and out["save_status"] == "PLATFORM":
        out["tested"] = verify(mcp, recipe_id, dict(ck.get("mapped") or {}))
    return out


def integra_state(row):
    """Integra's saved outline: {job, folder_id, card_ts, next, plan: [{name, state,
    ...}]}. The details of each skill and the notes are in the part rows."""
    raw = row.get("forge_state")
    if isinstance(raw, dict):               # a save in this run already put the dict there
        return raw
    try:
        state = json.loads(raw or "{}")
    except (TypeError, ValueError):
        state = {}
    return state if isinstance(state, dict) else {}


# The outline lives in one text column of 10,000 characters. Besides the plan and the progress it holds caches of what the
# project's recipes use (the fields, settings, objects, touched records): on a project with several systems those alone can
# fill it (2026-12-10 live: "text is too long (10054 characters, max allowed: 10000)" on an Airtable / Salesforce genie). Before every
# save the caches are cut until it fits, the least useful first; the plan and the progress are never touched.
STATE_CACHES = ("project_fields", "project_touch", "project_labels", "project_filters", "project_settings", "project_objects")


def fit_state(state, limit=COLUMN_LIMIT):
    """The outline cut to fit the column (the same object when it already fits). Fields are shortened first (25, 12, 6 per record),
    then the settings, then whole caches one at a time; dropping a cache also drops project_reads so the next call reads the recipes
    again instead of trusting an empty cache."""
    fits = lambda value: len(to_column(value)) <= limit
    if not isinstance(state, dict) or fits(state):
        return state
    out = dict(state)
    for cap in (25, 12, 6):
        if isinstance(out.get("project_fields"), dict):
            out["project_fields"] = {k: list(v)[:cap] for k, v in out["project_fields"].items()}
        if fits(out):
            return out
    if isinstance(out.get("project_settings"), dict):
        for cap in (12, 6, 3):
            out["project_settings"] = {k: dict(list(v.items())[:cap]) for k, v in out["project_settings"].items()}
            if fits(out):
                return out
    for key in STATE_CACHES:
        if key in out:
            out.pop(key)
            out.pop("project_reads", None)
            if fits(out):
                return out
    return out


def channel_ids(values):
    if not isinstance(values, (list, tuple)):
        return []
    return list(dict.fromkeys(channel for channel in values
                              if isinstance(channel, str) and re.fullmatch(r"[CG][A-Z0-9]+", channel)))


def setup_channels(row):
    """The draft's primary channel followed by its additional destinations."""
    return channel_ids([row.get("channel")] + channel_ids(integra_state(row).get("additional_channels")))


def channel_mentions(channels):
    shown = ", ".join("<#{}>".format(channel) for channel in channels[:SUMMARY_LIST_MAX])
    extra = len(channels) - SUMMARY_LIST_MAX
    return shown + (" and {} more".format(extra) if extra > 0 else "")


def clear_integra_retry(state):
    state.pop(PY_PENDING, None)
    for key in ("retry_count", "retry_error", "retry_create", "resume_genie_id"):
        state.pop(key, None)


def skill_mode(state, default=SKILLS_ALL):
    """Read the selected mode. Older builds without a saved mode default to all skills."""
    mode = state.get("skill_mode")
    return mode if mode in (SKILLS_ALL, SKILLS_PICK, SKILLS_NONE) else default


def wanted(state):
    """The planned skills still to build or built: everything the person didn't leave out."""
    return [e for e in state.get("plan") or [] if e.get("state") != "skipped"]


# When a genie goes live (Confirm), or an "add skills" run ends, the rows the build wrote only for itself are deleted:
# Integra's part rows (forge:<thread_ts>:s0.., notes; record_type forge_part), and an "add skills" run's own copy of the
# genie's row. What the live genie still uses stays: its own row, its genie_channel links, its kb_doc rows and the audit
# rows. The `part_cleanup` input = on | off, blank = on; off keeps every row, as before. A delete that fails is a
# warning: it never stops a genie from going live.
PART_CLEANUP_MODES = ("on", "off")
PART_CLEANUP_DEFAULT = "on"


def part_cleanup_mode(value):
    """"on" or "off": the `part_cleanup` input, blank = PART_CLEANUP_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in PART_CLEANUP_MODES else PART_CLEANUP_DEFAULT


# `hello_questions` = on | off, blank = on: off = Integra is not asked for hello questions and none are stored (as before).
HELLO_QUESTIONS_MODES = ("on", "off")
HELLO_QUESTIONS_DEFAULT = "on"


def hello_questions_mode(value):
    """"on" or "off": the `hello_questions` input, blank = HELLO_QUESTIONS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in HELLO_QUESTIONS_MODES else HELLO_QUESTIONS_DEFAULT


def clean_up_setup(ctx, setup_key, run_row=None):
    """Delete this setup's part rows (and, for an "add skills" run, the run's own row) when part_cleanup is on.
    Returns how many rows were deleted. Never raises."""
    if part_cleanup_mode((getattr(ctx, "input", None) or {}).get("part_cleanup")) != "on":
        return 0
    try:
        deleted = ctx.delete_setup_parts(setup_key)
        if run_row is not None:
            ctx.delete_row(run_row)
            deleted += 1
    except Exception as exc:                                                  # noqa: BLE001
        ctx.warnings.append("clean-up of the build's rows: " + _text(str(exc), 160))
        return 0
    return deleted


def integra_part_key(setup_key, name):
    """The record_key of one of Integra's part rows: forge:<thread_ts>:s0 .. s5, notes."""
    return "forge:{}:{}".format(setup_key[len(DRAFT_PREFIX):], name)


# 2026-12-09, the user's ask: the hello message of a genie shows 2-3 questions under each project. Integra writes them in
# the plan job, one `ASK_ABOUT <project name> => question | question | question` line per project inside project_knowledge
# (no new output field in Workato). They are cut out of the notes (the genie's instructions never see them), kept in the
# notes part row, and put on the projects of the genie row at Confirm as `questions`. The responder shows them.
ASK_LINE = re.compile(r"(?im)^[ \t>*\u2022-]*ASK[ _]ABOUT[ \t]+(.+?)[ \t]*=>[ \t]*(.+?)[ \t]*$")
ASK_PER_PROJECT = 3
ASK_QUESTION_MAX = 140
ASK_COLUMN_MAX = 2400            # characters of questions kept in the notes part row


HELLO_QUESTIONS_NOTE = ("for every project in `projects`, end project_knowledge with one line "
                        "`ASK_ABOUT <project name exactly as given> => question 1 | question 2 | question 3`: "
                        "up to 3 questions a person could ask this genie about THAT project, each under 120 characters. "
                        "The first says what the project does; the others are about its recipes (the field mapping of a "
                        "named recipe, where the data goes, how a named flow works), naming real recipes, systems or "
                        "objects you read. Each works typed as it is, read-only, and no question asks for a change.")


def split_ask_lines(knowledge):
    """(the notes without the ASK_ABOUT lines, {project name: [questions]})."""
    asked = {}
    for name, questions in ASK_LINE.findall(str(knowledge or "")):
        items = clean_ask(questions.split("|"))
        if items:
            asked.setdefault(" ".join(name.split()), items)
    notes = re.compile(ASK_LINE.pattern + r"\n?", ASK_LINE.flags).sub("", str(knowledge or ""))
    return notes.strip(), fit_ask(asked)


def clean_ask(items):
    """Short, distinct, one-line questions (at most ASK_PER_PROJECT), each ending in a question mark or as typed."""
    out = []
    for item in items if isinstance(items, list) else []:
        text = " ".join(str(item or "").split())
        text = re.sub(r"^(?:[-*\u2022]|\d+[.)])\s*", "", text).strip(" \"'`")
        if len(text) > ASK_QUESTION_MAX:
            text = text[:ASK_QUESTION_MAX - 1].rstrip() + "\u2026"
        if len(text) >= 8 and text.lower() not in [q.lower() for q in out]:
            out.append(text)
    return out[:ASK_PER_PROJECT]


def fit_ask(asked):
    """The questions that fit ASK_COLUMN_MAX characters (whole projects, in order)."""
    kept = {}
    for name, items in asked.items():
        if len(json.dumps(dict(kept, **{name: items}), ensure_ascii=False)) > ASK_COLUMN_MAX:
            break
        kept[name] = items
    return kept


def _name_key(name):
    return re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()


def project_for(name, projects):
    """The project Integra meant by `name`: the same name (case, spacing and punctuation aside), else the only
    project whose name starts with it or is part of it."""
    key = _name_key(name)
    if not key:
        return None
    exact = [p for p in projects if _name_key(p.get("name")) == key]
    if exact:
        return exact[0]
    near = [p for p in projects if _name_key(p.get("name")) and (
        _name_key(p.get("name")).startswith(key) or key.startswith(_name_key(p.get("name"))))]
    return near[0] if len(near) == 1 else None


def with_questions(projects, asked):
    """(the projects with `questions` put on the ones Integra wrote them for, how many got them). A project that
    has questions already keeps them; nothing is added when the column would no longer fit."""
    out, count = [dict(p) for p in projects], 0
    for name, items in (asked or {}).items():
        project = project_for(name, out)
        items = clean_ask(items)
        if project is None or project.get("questions") or not items:
            continue
        project["questions"] = items
        count += 1
    if len(to_column(out)) > COLUMN_LIMIT:
        return [dict(p) for p in projects], 0
    return out, count


def cap_lines(text, limit):
    """Cut text to at most `limit` characters, at a line end where there is one."""
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return (cut.rsplit("\n", 1)[0] if "\n" in cut else cut).rstrip()


def bound(value):
    """Cut the long strings and lists inside a spec or result, so a part row
    always fits its column."""
    if isinstance(value, str):
        return _text(value, SPEC_TEXT_MAX)
    if isinstance(value, list):
        return [bound(item) for item in value[:SPEC_ITEMS_MAX]]
    if isinstance(value, dict):
        return {key: bound(item) for key, item in value.items()}
    return value


def built_skills(state):
    """The skills column: the planned skills Integra built, as the confirm step and
    the recipe start need them."""
    return [{key: entry[key] for key in ("handle", "name", "recipe_id", "save_status")
             if entry.get(key) not in (None, "")}
            for entry in state.get("plan") or [] if entry.get("state") == "built"]


def _integra_plan(raw, limit=MAX_SKILLS):
    """Integra's plan_json: a list of skill specs (or {"skills": [...]}), at most `limit`."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw.strip() or "[]")
        except ValueError:
            return []
    if isinstance(raw, dict):
        raw = raw.get("skills") or []
    return [plan_returns(s) for s in raw if isinstance(s, dict) and s.get("name")][:limit] \
        if isinstance(raw, list) else []


def plan_returns(spec):
    """A plan entry with its returned fields under `returns`. Integra's output schema (set on the Assign task step)
    calls them `outputs`, a list of field names; the job description says `returns`, a list of {name}. Both are
    read: `returns` wins when it has anything, and nothing else in the entry changes."""
    if spec.get("returns") or not isinstance(spec.get("outputs"), list):
        return spec
    fields = [{"name": str(f)} if not isinstance(f, dict) else f for f in spec["outputs"] if f]
    return dict(spec, returns=fields) if fields else spec


def plan_unreadable(raw):
    """True when Integra sent a plan_json that held something, but no skill could be read from it
    (broken or cut-off JSON, entries with no name). An empty plan ([], {}, {"skills": []}, null or
    nothing at all) is a real "nothing to plan", not this."""
    if isinstance(raw, (list, dict)):
        text = json.dumps(raw, separators=(",", ":"))
    else:
        text = re.sub(r"\s+", "", str(raw or ""))
    return text not in ("", "[]", "{}", "null", '{"skills":[]}') and not _integra_plan(raw)


def _minutes_since(iso):
    try:
        then = datetime.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - then).total_seconds() / 60


def _integra_skills(raw):
    """Integra's skills_json: a list of {handle, name, recipe_id, ...}. Accepts the
    list itself or JSON text; anything without a handle is dropped."""
    skills = raw if isinstance(raw, list) else _load_list(str(raw or "").strip())
    return [s for s in skills if isinstance(s, dict) and (s.get("handle") or s.get("skill_handle"))]


# --------------------------------------------------------------------------
# Step handlers. Each returns the step the setup is now on.
# --------------------------------------------------------------------------

def channel_genies(table, channel, include_paused, keyword=""):
    """Find the genies registered here and follow links to their original rows."""
    statuses = [STATUS_ACTIVE, STATUS_PAUSED] if include_paused else [STATUS_ACTIVE]
    filters = [{"record_type": {"$in": [RECORD_TYPE, GENIE_CHANNEL_TYPE]}},
               {"channel": {"$eq": channel}}, {"status": {"$in": statuses}}]
    if keyword:
        filters.append({"invoke_keyword": {"$eq": keyword}})
    rows, error = table.search({"$and": filters}, 200)
    if error:
        return [], error
    genies = [row for row in rows if row.get("record_type") != GENIE_CHANNEL_TYPE]
    links = {(row["id"], row.get("invoke_keyword")) for row in rows
             if row.get("record_type") == GENIE_CHANNEL_TYPE and row.get("id")}
    if links:
        parents, error = table.search({"$and": [{"record_type": {"$eq": RECORD_TYPE}},
                                                {"status": {"$in": statuses}},
                                                {"id": {"$in": sorted({handle for handle, _ in links})}}]}, 200)
        local_keys = {row.get("record_key") for row in genies}
        genies.extend(row for row in parents if (row.get("id"), row.get("invoke_keyword")) in links
                      and row.get("record_key") not in local_keys)
    return sorted(genies, key=lambda row: row.get("status") != STATUS_ACTIVE), error


def channel_with_keyword(table, channels, keyword):
    for channel in channels:
        genies, error = channel_genies(table, channel, include_paused=True, keyword=keyword)
        if genies or error:
            return channel, error
    return "", None


def handle_start(ctx):
    root = ctx.click["thread_ts"] or ctx.click["message_ts"]
    if not root or not ctx.click["channel"]:
        raise StepError("start needs channel and message_ts from the Slack trigger")
    key = DRAFT_PREFIX + root
    row = ctx.load(key, required=False)
    user = ctx.person()
    ctx.save(row, {
        "record_type": RECORD_TYPE, "record_key": key, "status": STATUS_STARTED,
        "setup_thread_ts": root, "channel": ctx.click["channel"],
        "creator_id": ctx.click["user_id"], "creator_name": user["name"],
        "creator_email": user["email"], "id": ctx.master_genie,
        "created_at": (row or {}).get("created_at") or now_iso(),
    })
    ctx.key = key
    # A paused genie is listed too: it still owns its keyword here, and Resume is on its card.
    genies, error = channel_genies(ctx.table, ctx.click["channel"], MANAGE_LIFECYCLE)
    if error:
        ctx.warnings.append(error)
    if genies:
        # A genie already lives here: manage it, or make another.
        post_chooser(ctx, key, genies)
        return "choose"
    post_persona(ctx, key)
    return "persona"


def post_persona(ctx, key):
    banner = ctx.input.get("banner_url")
    picker = str(ctx.input.get("persona_picker") or "").strip().lower()
    picker = picker if picker in PERSONA_PICKERS else "list"
    try:
        ctx.post("What kind of genie do you want?", persona_blocks(key, banner_url=banner,
                                                                  picker=picker))
    except StepError as exc:
        if picker == "carousel":
            # Slack refused the cards (a client or workspace without carousels): the
            # dropdown always works, so the setup is never blocked by the new look.
            ctx.warnings.append("persona_picker carousel was refused ({}); posted the list "
                                "instead".format(exc))
            ctx.slack.errors = []
            ctx.post("What kind of genie do you want?", persona_blocks(key, banner_url=banner))
            return
        if not banner_blocks(banner):
            raise
        # Most likely Slack couldn't fetch the image: never let the banner
        # block the setup. Post without it and say why.
        ctx.warnings.append("banner_url could not be shown (Slack must be able to fetch it "
                            "publicly over https); posted without it")
        ctx.slack.errors = []
        ctx.post("What kind of genie do you want?", persona_blocks(key))


def handle_new(ctx):
    """Create a new genie, from the chooser."""
    ctx.load(ctx.click["key"])
    post_persona(ctx, ctx.key)
    ctx.done(":white_check_mark: Creating a new genie")
    return "persona"


def handle_persona(ctx):
    row = ctx.load(ctx.click["key"])
    picked = _state(ctx.click["state"], "gc_persona", "gc_persona_select")
    persona = ((picked.get("selected_option") or {}).get("value") or "")
    if persona not in PERSONA_BY_KEY:
        ctx.rerender("Pick a persona first.", persona_blocks(ctx.key, "Pick a persona first."))
        return "persona"
    return save_persona(ctx, row, persona)


def handle_persona_pick(ctx):
    """A persona card's Choose button: the persona is in the button's value."""
    row = ctx.load(ctx.click["key"])
    persona = ctx.click.get("arg") or ""
    if persona not in PERSONA_BY_KEY:
        ctx.warnings.append("persona card carried an unknown persona: {!r}".format(persona))
        ctx.rerender("Pick a persona first.", persona_blocks(
            ctx.key, "Pick a persona first.", picker="carousel"))
        return "persona"
    return save_persona(ctx, row, persona)


def save_persona(ctx, row, persona):
    projects = ctx.projects()
    ctx.save(row, {"persona": persona, "status": STATUS_PERSONA})
    # Next step first, then mark this one done: if the post fails, this
    # message keeps its Submit button and the user can simply try again.
    ctx.post("Which Workato projects?",
             projects_blocks(ctx.key, projects, 0, _load_list(row.get("workato_projects"))))
    ctx.done(":white_check_mark: *Persona:* " + PERSONA_BY_KEY[persona]["label"])
    return "projects"


def merge_picks(ctx, row, projects, page):
    """Saved picks from every page, with the page the click came from replaced
    by what is selected on it now. A page Slack sent no state for (nothing was
    touched) keeps its saved picks."""
    saved = _load_list(row.get("workato_projects"))
    on_page = _state(ctx.click["state"], "gc_projects", "gc_projects_select")
    if "selected_options" not in on_page:
        return saved
    by_id = {p["id"]: p for p in projects}
    page_ids = {p["id"] for p in project_page(projects, page)[0]}
    picks = [s for s in saved if s.get("id") not in page_ids]
    for option in on_page.get("selected_options") or []:
        try:
            project_id = json.loads(option.get("value") or "{}").get("id")
        except ValueError:
            continue
        project = by_id.get(project_id)
        if project and all(p.get("id") != project_id for p in picks):
            picks.append({"id": project["id"], "folder_id": project["folder_id"],
                          "name": project["name"]})
    return picks


def handle_projects_page(ctx):
    """'My project isn't listed' / 'Previous': keep this page's picks, show the
    other page in the same message."""
    row = ctx.load(ctx.click["key"])
    projects = ctx.projects()
    # The button's page is the page to go TO; the picks belong to the page shown.
    step = 1 if ctx.click["action_id"] == ACTION_PROJECTS_NEXT else -1
    current = ctx.click["page"] - step
    picks = merge_picks(ctx, row, projects, current)
    ctx.save(row, {"workato_projects": picks})
    ctx.slack.update(ctx.click["channel"], ctx.click["message_ts"], "Which Workato projects?",
                     projects_blocks(ctx.key, projects, ctx.click["page"], picks))
    return "projects"


def project_fields(ctx, projects, strict=False):
    """Read project assets and owners. Manage edits require a complete asset refresh before saving."""
    chosen = [dict(project) for project in projects]
    assets = []
    for project in chosen:
        folder = project.get("folder_id")
        found, error = folder_assets(ctx.workato_token, folder) if folder else ([], "Missing folder ID.")
        if error:
            if strict:
                raise StepError("Could not load assets for {}: {}".format(project.get("name") or "a project", error))
            ctx.warnings.append(error)
        assets.extend(found)
        owner = (project.get("owner") if strict else None) or ctx.project_owner(project, found)
        if owner:
            project["owner"] = owner
        else:
            project.pop("owner", None)        # don't keep one from an earlier Submit
    grouped = group_assets(assets)
    ctx.asset_types = ["{}: {}".format(k, v) for k, v in sorted(grouped["types"].items())]

    fields = {"workato_projects": chosen,
              # who owns each project, kept in a column of its own (no emails: name + Slack mention)
              "project_owner": fit_column(
                  [dict(project=p.get("name"), **p["owner"]) for p in chosen if p.get("owner")],
                  "project_owner", ctx.warnings)}
    for column in ("recipes", "lookup_tables", "data_tables", "other_assets"):
        fields[column] = fit_column(grouped[column], column, ctx.warnings)
    ctx.counts = {c: len(fields[c]) for c in ("recipes", "lookup_tables", "data_tables")}
    return fields


def handle_projects(ctx):
    row = ctx.load(ctx.click["key"])
    projects = ctx.projects()
    chosen = merge_picks(ctx, row, projects, ctx.click["page"])
    if not chosen:
        ctx.rerender("Pick at least one project.",
                     projects_blocks(ctx.key, projects, ctx.click["page"], chosen,
                                     "Pick at least one project."))
        return "projects"

    ctx.save(row, dict(project_fields(ctx, chosen), status=STATUS_PROJECTS))

    ctx.post("Name it and pick channels", details_blocks(ctx.key, {
        "channels": setup_channels(row), "skill_mode": integra_state(row).get("skill_mode"),
    }))
    ctx.done(":white_check_mark: *Projects:* {}\n{} recipes · {} lookup tables · "
             "{} data tables".format(project_links(chosen, len(chosen)),
                                     ctx.counts["recipes"], ctx.counts["lookup_tables"],
                                     ctx.counts["data_tables"]))
    return "details"


def already_running(ctx, row, running=(STATUS_BUILDING, STATUS_KB_ATTACHING)):
    """The step to report when this setup is already past the one just clicked, "" when
    it isn't: the same click run twice (a recipe retry) must not start it again. Past it
    means Integra is building, or the recipe is attaching the knowledge base's documents."""
    status = row.get("status")
    age = _minutes_since(row.get("updated_at"))
    if status in running and age is not None and age < BUILDING_FRESH_MINUTES:
        ctx.warnings.append("already {} (updated {:.0f} min ago): duplicate run ignored".format(
            "building" if status == STATUS_BUILDING else "attaching documents", age))
        return "build" if status == STATUS_BUILDING else "kb"
    return ""


LIVE_STATUSES = (STATUS_ACTIVE, STATUS_DETAILS, STATUS_KB, STATUS_KB_ATTACHING, STATUS_BUILDING,
                 STATUS_BUILT, STATUS_BUILD_FAILED)     # a genie that exists or is being built


def duplicate_errors(ctx, row, name, keyword, channels):
    """Why this name or keyword can't be used: another genie already has it, in any channel.
    Cancelled and unfinished (not yet named) setups don't count, nor does this setup itself."""
    rows, error = ctx.table.search({"record_type": {"$eq": RECORD_TYPE}}, 500)
    if error:
        ctx.warnings.append(error)
    name_error = keyword_error = ""             # the first clash of each kind is enough to say
    for other in rows:
        if other.get("record_key") == row.get("record_key") or other.get("status") not in LIVE_STATUSES:
            continue
        where = "<#{}>".format(other.get("channel")) if other.get("channel") else "another channel"
        if not name_error and str(other.get("genie_name") or "").strip().lower() == name.lower():
            name_error = ("A genie named *{}* already exists in {}. Pick a different name."
                          .format(other.get("genie_name"), where))
        if not keyword_error and str(other.get("invoke_keyword") or "").strip().upper() == keyword:
            keyword_error = ("`{}` is already the keyword of *{}* in {}. Pick another keyword."
                             .format(keyword, other.get("genie_name") or "another genie", where))
    if not keyword_error:
        channel, error = channel_with_keyword(ctx.table, channels, keyword)
        if error:
            ctx.warnings.append(error)
        elif channel:
            keyword_error = "`{}` is already used by a genie in <#{}>. Pick another keyword.".format(keyword, channel)
    return [e for e in (name_error, keyword_error) if e]


def handle_details(ctx):
    row = ctx.load(ctx.click["key"])
    if row.get("status") == STATUS_BUILT:
        raise StepError("The genie is ready to confirm. Use its Confirm card to finish setup.")
    step = already_running(ctx, row)
    if step:
        return step
    state = ctx.click["state"]
    raw_name = _state(state, "gc_name", "gc_name_input").get("value")
    raw_keyword = _state(state, "gc_keyword", "gc_keyword_input").get("value")
    raw_purpose = _state(state, "gc_purpose", "gc_purpose_input").get("value")
    selection = _state(state, "gc_channel", "gc_channel_select")
    channels = setup_channels(row)
    if "selected_conversations" in selection:
        channels = channel_ids(selection["selected_conversations"])
    elif selection.get("selected_conversation"):
        channels = channel_ids([selection["selected_conversation"]])  # details cards posted before multi-select
    outline = integra_state(row)
    selected_mode = (_state(state, "gc_skill_mode", "gc_skill_mode_select").get("selected_option") or {}).get("value")
    mode = skill_mode({"skill_mode": selected_mode or outline.get("skill_mode")}, default=SKILLS_NONE)
    entered = {"genie_name": raw_name, "invoke_keyword": raw_keyword, "channels": channels,
               "genie_purpose": raw_purpose, "skill_mode": mode}

    name, name_error = check_name(raw_name)
    keyword, keyword_error = check_keyword(raw_keyword)
    purpose, purpose_error = check_purpose(raw_purpose)
    errors = [e for e in (name_error, keyword_error, purpose_error) if e]
    if not channels:
        errors.append("Pick at least one Slack channel.")
    if not errors:
        errors.extend(duplicate_errors(ctx, row, name, keyword, channels))
    if errors:
        message = " ".join(errors)
        ctx.rerender(message, details_blocks(ctx.key, entered, message))
        return "details"

    fields = {"genie_name": name, "invoke_keyword": keyword, "channel": channels[0],
              "genie_purpose": purpose, "status": STATUS_DETAILS,
              "forge_state": dict(outline, skill_mode=mode, additional_channels=channels[1:])}
    ctx.save(row, fields)
    ctx.post("Attach a knowledge base?", kb_blocks(ctx.key, {}, docs=ctx.kb_docs()))
    ctx.done(":white_check_mark: *{}* · keyword `{}` · {}".format(name, keyword, channel_mentions(channels)))
    return "kb"


def handle_kb_create(ctx):
    """Create knowledge base: both fields must be filled in, then Workato makes it in
    the genie's folder. With no documents picked the build starts. With some, the recipe
    is asked to attach them first (call_kb_attach, selected_kb_file) and kb_attach_result
    starts the build. A bad answer, or a refusal by Workato, re-renders this step with
    the reason, what was typed and what was picked; Skip is still there."""
    row = ctx.load(ctx.click["key"])
    # Not while attaching: the same click run again re-asks for the attach below, so a
    # recipe retry of a run that never answered doesn't leave the build waiting.
    step = already_running(ctx, row, (STATUS_BUILDING,))
    if step:
        return step
    state = ctx.click["state"]
    raw_name = _state(state, "gc_kb_name", "gc_kb_name_input").get("value")
    raw_description = _state(state, "gc_kb_description", "gc_kb_description_input").get("value")
    raw_when = _state(state, "gc_kb_when", "gc_kb_when_input").get("value")
    docs = ctx.kb_docs()
    picked = ctx.picked_docs(docs)
    entered = {"kb_name": raw_name, "kb_description": raw_description, "kb_when": raw_when,
               "kb_files": [d["file_id"] for d in picked]}

    name, name_error = check_kb_name(raw_name)
    description, description_error = check_kb_description(raw_description)
    when, when_error = check_kb_when(raw_when)
    errors = [e for e in (name_error, description_error, when_error) if e]
    if errors and not any((v or "").strip() for v in (raw_name, raw_description, raw_when)):
        errors = ["Fill in a name, a description and when the genie should use it to create a "
                  "knowledge base, or click *Skip knowledge base* to carry on without one."]
    if errors:
        message = " ".join(errors)
        ctx.rerender(message, kb_blocks(ctx.key, entered, message, docs))
        return "kb"

    outline = integra_state(row)
    kb = outline.get("kb") or {}
    if kb.get("id"):
        # An earlier click made it (and then failed further on, or this click is run
        # again): never make a second.
        ctx.warnings.append("knowledge base {} was already made for this setup: reused"
                            .format(kb.get("name") or kb["id"]))
        if kb.get("attach") == "done":
            picked = []                 # its documents are in already: never attach twice
    else:
        try:
            kb = ctx.create_kb(row, name, kb_description(description, when))
            kb = dict(kb, about=description, use_when=when)     # Integra puts them in the genie
        except StepError as exc:
            message = str(exc)
            ctx.rerender(message, kb_blocks(ctx.key, entered, message, docs))
            return "kb"
    ctx.result.update({"kb_id": kb["id"], "kb_name": kb["name"]})
    if picked:
        # Nothing here can put documents in a knowledge base: hand them to the recipe
        # and wait for kb_attach_result. ts is this message, edited when that comes.
        kb = dict(kb, attach="pending", files=len(picked), ts=ctx.click["message_ts"])
        ctx.save_docs(row, picked)          # one row each: what a later resync re-sends
        ctx.save(row, {"forge_state": dict(outline, kb=kb), "status": STATUS_KB_ATTACHING})
        ctx.result.update({"call_kb_attach": True, "selected_kb_file": picked})
        ctx.done("{} *Knowledge base:* {} · attaching {} document{}: {}".format(
            LOADING_EMOJI, kb_link(kb), len(picked), "" if len(picked) == 1 else "s",
            _names([{"id": d["file_id"], "name": d["file_name"]} for d in picked], 5)))
        return "kb"
    ctx.save(row, {"forge_state": dict(outline, kb=kb), "status": STATUS_KB})
    ctx.start_integra(row, fresh=True)
    ctx.done(":white_check_mark: *Knowledge base:* {}".format(kb_link(kb)))
    return "build"


def handle_kb_attach_result(ctx):
    """The recipe has tried to attach the selected documents to the knowledge base.
    Called by the function recipe, not a button, with action_value = this step's
    record_key and channel / thread_ts from the step that asked (call_kb_attach):
    kb_attach_status = success, or failed with kb_attach_error. The outcome goes on the
    knowledge base's line in Slack and Integra starts. Documents that didn't go in never
    stop the build: the knowledge base exists, just empty."""
    row = ctx.load(ctx.click["key"])
    outline = integra_state(row)
    kb = dict(outline.get("kb") or {})
    if kb.get("attach") not in ("pending", "done", "failed"):
        raise StepError("No knowledge base is waiting for its documents. Type `recipeconfig` "
                        "to start again.")
    step = already_running(ctx, row, (STATUS_BUILDING,))
    if step:
        return step
    if kb.get("resync"):
        return finish_resync(ctx, row, outline, kb)
    if kb["attach"] == "pending":
        failure = attach_failure(ctx)
        ctx.mark_docs(row, ctx.kb_doc_rows(row), failure)
        kb["attach"] = "failed" if failure else "done"
        if failure:
            kb["reason"] = _text(failure, 200)
            text = (":warning: *Knowledge base:* {} · its documents weren't attached: {}. "
                    "It was created empty: add them in Workato.".format(
                        kb_link(kb), kb["reason"]))
        else:
            text = (":white_check_mark: *Knowledge base:* {} · {} document{} attached"
                    .format(kb_link(kb), kb.get("files"),
                            "" if kb.get("files") == 1 else "s"))
        ctx.slack.update(ctx.click["channel"], kb.get("ts"), text, done_blocks(text))
        ctx.save(row, {"forge_state": dict(outline, kb=kb), "status": STATUS_KB})
    else:
        # Recorded by an earlier run that then failed to start Integra: carry on from there.
        ctx.warnings.append("the documents' outcome ({}) was already recorded: carrying on "
                            "to Integra".format(kb["attach"]))
    ctx.result.update({"kb_id": kb["id"], "kb_name": kb.get("name", "")})
    ctx.start_integra(row, fresh=True)
    return "build"


def attach_failure(ctx):
    """Why the documents didn't go in, "" when they did (kb_attach_status / kb_attach_error)."""
    status = str(ctx.input.get("kb_attach_status") or "").strip().lower()
    failure = str(ctx.input.get("kb_attach_error") or "").strip()
    if not failure and status not in KB_ATTACH_OK:
        failure = ("the recipe reported {}".format(status) if status
                   else "the recipe sent no kb_attach_status")
    return failure


def begin_resync(ctx, row, docs):
    """Ask the recipe to put every registered document into the knowledge base again. The
    knowledge base's documents are upserted by their Drive ID, so this replaces their content
    and never duplicates one. Reuses the attach hand-off: call_kb_attach / selected_kb_file,
    then the recipe calls kb_attach_result, which finish_resync answers."""
    outline = integra_state(row)
    kb = dict(outline.get("kb") or {})
    picked = [{"file_name": d.get("file_name") or d["file_id"], "file_id": d["file_id"]}
              for d in docs]
    kb.update(attach="pending", resync=True, files=len(picked), ts=ctx.click["message_ts"])
    ctx.save(row, {"forge_state": dict(outline, kb=kb)})
    ctx.result.update({"call_kb_attach": True, "selected_kb_file": picked,
                       "kb_id": kb["id"], "kb_name": kb.get("name", "")})
    ctx.audit(row, "knowledge base resync started: {} document{}".format(
        len(picked), "" if len(picked) == 1 else "s"))
    return picked


def finish_resync(ctx, row, outline, kb):
    """The recipe has put the documents in again (or failed). Shows the manage card with the
    outcome when a person asked; a scheduled run is silent unless it failed, and then the
    genie's managers are told."""
    failure = attach_failure(ctx)
    ctx.mark_docs(row, ctx.kb_doc_rows(row), failure)
    ts = kb.pop("ts", "")
    kb.pop("resync", None)
    kb["attach"] = "failed" if failure else "done"
    if failure:
        kb["reason"] = _text(failure, 200)
    ctx.save(row, {"forge_state": dict(outline, kb=kb)})
    ctx.audit(row, "knowledge base resync " + ("failed: " + kb["reason"] if failure else "done"))
    ctx.result.update({"kb_id": kb["id"], "kb_name": kb.get("name", "")})
    note = (":warning: The sync failed: {}".format(kb["reason"]) if failure
            else ":white_check_mark: Knowledge base synced.")
    if ts:
        ctx.slack.update(ctx.click["channel"], ts, "Manage " + str(row.get("genie_name")),
                         manage_blocks(row.get("record_key"), row, ctx.kb_doc_rows(row), note))
    elif failure:
        ctx.notify_managers(row, ":warning: The daily knowledge base sync for *{}* failed: {}"
                            .format(row.get("genie_name"), kb["reason"]))
    return "manage"


def handle_choose_manage(ctx):
    """Manage on the chooser, and Back from any manage form: show the manage card."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    ctx.show("Manage " + str(row.get("genie_name")),
             manage_blocks(ctx.key, row, ctx.kb_doc_rows(row)))
    return "manage"


def handle_manage_projects(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    if row.get("status") not in (STATUS_ACTIVE, STATUS_PAUSED) or not row.get("id"):
        return show_manage(ctx, row, ":warning: Confirm the genie before changing its projects.")

    action = ctx.click["action_id"]
    adding = action in (ACTION_PROJECTS_ADD, ACTION_PROJECTS_ADD_APPLY)
    applying = action in (ACTION_PROJECTS_ADD_APPLY, ACTION_PROJECTS_REMOVE_APPLY)
    current = _load_list(row.get("workato_projects"))
    current_ids = {project_choice_id(project) for project in current}
    candidates = ([project for project in ctx.projects() if project_choice_id(project) not in current_ids]
                  if adding else current)
    if not candidates:
        note = "All available projects are already on this genie." if adding else "This genie has no projects."
        return show_manage(ctx, row, note)

    select = _state(ctx.click["state"], "gc_projects", "gc_projects_select")
    picked = {str(option["value"]) for option in select.get("selected_options") or [] if option.get("value")}
    if not applying or not picked:
        ctx.show("Add projects" if adding else "Remove projects", manage_project_blocks(
            ctx.key, candidates, ctx.click["page"], adding, "Pick at least one project." if applying else ""))
        return "manage"

    changed = [project for project in candidates if project_choice_id(project) in picked]
    if not changed:
        return show_manage(ctx, row, "Those selections have already been applied or are no longer available.")
    chosen = current + changed if adding else [project for project in current if project_choice_id(project) not in picked]
    fields = project_fields(ctx, chosen, strict=True)
    if len(to_column(fields["workato_projects"])) > COLUMN_LIMIT:
        raise StepError("The project list exceeds the genie console's storage limit. Pick fewer projects.")

    # Asset reads take time. Save against the latest row and detect a competing project edit.
    latest = ctx.load(ctx.key)
    ctx.require_manager(latest)
    if (_load_list(latest.get("workato_projects")) != current or
            latest.get("status") not in (STATUS_ACTIVE, STATUS_PAUSED)):
        return show_manage(ctx, latest, ":warning: The genie changed while loading assets. Review its projects and try again.")
    fields["forge_state"] = dict(integra_state(latest), projects_updated=True)
    ctx.save(latest, fields)
    verb = "Added" if adding else "Removed"
    label = "project" if len(changed) == 1 else "projects"
    try:
        ctx.audit(latest, "{} {}: {}".format(verb, label, _text(_names(changed, 6), 400)))
    except StepError as exc:
        ctx.warnings.append(str(exc))
    note = ":white_check_mark: {} {} {}. {} recipes · {} lookup tables · {} data tables.".format(
        verb, len(changed), label, ctx.counts["recipes"], ctx.counts["lookup_tables"], ctx.counts["data_tables"])
    if adding:
        note += (" Resume the genie before using *Add skills*." if latest.get("status") == STATUS_PAUSED else
                 " Use *Add skills* to build lookups for the updated projects.")
    elif _load_list(latest.get("skills")):
        note += " Use *Remove skills* to review attached lookups for the removed projects."
    return show_manage(ctx, latest, note)


def show_channel_picker(ctx, row, note=""):
    cursor = ctx.click["arg"]
    channels, next_cursor = ctx.slack.shared_channels(ctx.click["user_id"], cursor)
    channels.pop(row.get("channel"), None)
    if channels:
        links, error = ctx.table.search({"$and": [
            {"record_type": {"$eq": GENIE_CHANNEL_TYPE}}, {"id": {"$eq": row["id"]}},
            {"invoke_keyword": {"$eq": row.get("invoke_keyword")}},
            {"channel": {"$in": sorted(channels)}}]}, 200)
        if error:
            raise StepError(error)
        for link in links:
            channels.pop(link.get("channel"), None)
    blocks = _error(note) + channel_picker_blocks(ctx.key, channels, cursor, next_cursor)
    return channel_message(ctx, "Add genie to a channel", blocks)


def channel_message(ctx, text, blocks):
    # The app can be in private channels. Keep their names visible only to this manager.
    if not ctx.slack.whisper(ctx.click["channel"], ctx.click["user_id"], ctx.click["thread_ts"],
                             text, blocks):
        raise StepError("Slack couldn't show the channel picker or confirmation. Try again from Manage.")
    return "manage"


def shareable_genie(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    if (row.get("status") not in (STATUS_ACTIVE, STATUS_PAUSED)
            or not row.get("id") or not row.get("invoke_keyword")):
        raise StepError("Only a live or paused genie can be added to another channel.")
    return row


def handle_channels(ctx):
    return show_channel_picker(ctx, shareable_genie(ctx))


def ensure_channel_link(ctx, row, channel):
    key = "genie_channel:{}:{}".format(row["id"], channel)
    if ctx.load(key, required=False) is None:
        # The original row's status controls answering in every linked channel.
        ctx.save(None, {"record_type": GENIE_CHANNEL_TYPE, "record_key": key,
                        "id": row["id"], "channel": channel, "status": STATUS_ACTIVE,
                        "invoke_keyword": row["invoke_keyword"], "created_at": now_iso()})


def handle_channels_save(ctx):
    row = shareable_genie(ctx)
    picked = _state(ctx.click["state"], "gc_channel_picker", "gc_channel_pick").get("selected_option") or {}
    channel = picked.get("value")
    if not channel:
        return show_channel_picker(ctx, row, "Select a channel first.")
    channels, _ = ctx.slack.shared_channels(ctx.click["user_id"], ctx.click["arg"])
    if channel not in channels:
        message = "The channel is no longer available. Reopen Add to channel to choose again."
        return channel_message(ctx, message, done_blocks(message))
    keyword = row.get("invoke_keyword")
    genies, error = channel_genies(ctx.table, channel, include_paused=True, keyword=keyword)
    if error:
        raise StepError(error)
    if channel == row.get("channel") or any(genie.get("id") == row["id"] for genie in genies):
        message = "This genie is already linked to <#{}>.".format(channel)
        return channel_message(ctx, message, done_blocks(message))
    if genies:
        message = "`{}` is already used by another genie in <#{}>.".format(keyword, channel)
        return channel_message(ctx, message, done_blocks(message))
    ensure_channel_link(ctx, row, channel)
    try:
        ctx.audit(row, "genie linked to channel " + channel)
    except StepError as exc:
        ctx.warnings.append(str(exc))
    message = ":white_check_mark: Added to <#{}>. {}".format(
        channel, "Resume the genie to use it there." if row.get("status") == STATUS_PAUSED else
        "Type `{}` there to use it.".format(keyword))
    return channel_message(ctx, message, done_blocks(message))


def handle_resync(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    kb = integra_state(row).get("kb") or {}
    docs = ctx.kb_doc_rows(row)
    if not kb.get("id") or not docs:
        ctx.show("Manage " + str(row.get("genie_name")), manage_blocks(
            ctx.key, row, docs, ":warning: There is no knowledge base with documents to sync."))
        return "manage"
    picked = begin_resync(ctx, row, docs)
    ctx.done("{} *Knowledge base:* {} · syncing {} document{}: {}".format(
        LOADING_EMOJI, kb_link(kb), len(picked), "" if len(picked) == 1 else "s",
        _names([{"id": d["file_id"], "name": d["file_name"]} for d in picked], 5)))
    return "manage"


def handle_kb_resync(ctx):
    """The daily sync, once per genie (action_value = its row key). No person to answer: the
    result goes in the table and, if it failed, to the genie's managers. Only an active
    genie is synced: a draft, cancelled or half-built setup is left alone."""
    row = ctx.load(ctx.click["key"])
    kb = integra_state(row).get("kb") or {}
    docs = ctx.kb_doc_rows(row)
    ctx.click["channel"] = ctx.click["channel"] or str(row.get("channel") or "")
    if row.get("status") != STATUS_ACTIVE:
        ctx.warnings.append("{} is not active ({}): not synced".format(ctx.key, row.get("status")))
        return "manage"
    if not kb.get("id") or not docs:
        ctx.warnings.append("nothing to sync for {}".format(ctx.key))
        return "manage"
    begin_resync(ctx, row, docs)
    return "manage"


def handle_kb_sync_list(ctx):
    """The genies the daily sync should visit: active ones that have a knowledge base."""
    rows, error = ctx.table.search({"$and": [{"record_type": {"$eq": RECORD_TYPE}},
                                             {"status": {"$eq": STATUS_ACTIVE}}]}, 200)
    if error:
        raise StepError(error)
    ctx.result["sync_keys"] = [{"record_key": r["record_key"]} for r in rows
                               if (integra_state(r).get("kb") or {}).get("id")]
    return "manage"


def handle_docs(ctx):
    """Add documents: offer the Drive files that are not in the knowledge base yet. The list
    comes with this click (kb_doc_detail: the Click recipe fetches it for this button)."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    if not (integra_state(row).get("kb") or {}).get("id"):
        ctx.show("Manage " + str(row.get("genie_name")), manage_blocks(
            ctx.key, row, ctx.kb_doc_rows(row), ":warning: This genie has no knowledge base."))
        return "manage"
    offered = ctx.kb_docs()
    if not offered:
        ctx.warnings.append("no kb_doc_detail on this click: the Click recipe must fetch the "
                            "Drive file list for gc_console_docs")
    registered = {d["file_id"] for d in ctx.kb_doc_rows(row)}
    ctx.show("Add documents", docs_form_blocks(ctx.key, offered, registered))
    return "manage"


def handle_docs_save(ctx):
    """Register the picked documents (one row each) and sync the whole knowledge base."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    kb = integra_state(row).get("kb") or {}
    offered = ctx.kb_docs()                # recovered from the dropdown in the clicked message
    picked = ctx.picked_docs(offered)
    registered = {d["file_id"] for d in ctx.kb_doc_rows(row)}
    if not picked:
        ctx.show("Add documents", docs_form_blocks(ctx.key, offered, registered,
                                                   "Pick at least one document."))
        return "manage"
    ctx.save_docs(row, picked)
    ctx.audit(row, "documents added: {}".format(
        ", ".join(_text(d["file_name"], 40) for d in picked[:5])))
    docs = ctx.kb_doc_rows(row)
    shown = begin_resync(ctx, row, docs)
    ctx.done("{} *Knowledge base:* {} · adding {} and syncing {} document{}".format(
        LOADING_EMOJI, kb_link(kb), len(picked), len(shown), "" if len(shown) == 1 else "s"))
    return "manage"


def manage_kb_mode(value):
    """"on" or "off": the `manage_kb` input, blank = MANAGE_KB_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in MANAGE_KB_MODES else MANAGE_KB_DEFAULT


def lifecycle_mode(value):
    """"on" or "off": the `lifecycle` input, blank = LIFECYCLE_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in LIFECYCLE_MODES else LIFECYCLE_DEFAULT


def analyst_skill_always_mode(value):
    """"on" or "off": the `analyst_skill_always` input, blank = ANALYST_SKILL_ALWAYS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in ANALYST_SKILL_ALWAYS_MODES else ANALYST_SKILL_ALWAYS_DEFAULT


def data_table_skills_mode(value):
    """"on" or "off": the `data_table_skills` input, blank = DATA_TABLE_SKILLS_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in DATA_TABLE_SKILLS_MODES else DATA_TABLE_SKILLS_DEFAULT


def kb_add_refusal(ctx, row):
    """Why a knowledge base can't be added to this genie now, "" when it can."""
    if not MANAGE_KB_ADD:
        return "Adding a knowledge base from here is switched off."
    if (integra_state(row).get("kb") or {}).get("id"):
        return "This genie already has a knowledge base. Use *Add documents* to put more in it."
    if row.get("status") != STATUS_ACTIVE or not str(row.get("id") or "").startswith("gin-"):
        return "A knowledge base can only be added to a genie that is live."
    return ""


def handle_kb_add(ctx):
    """Add knowledge base: the form, for a genie that has none. The Drive file list comes with
    this click (kb_doc_detail), like Add documents; without it the knowledge base starts empty."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    refusal = kb_add_refusal(ctx, row)
    if refusal:
        ctx.show("Manage " + str(row.get("genie_name")),
                 manage_blocks(ctx.key, row, ctx.kb_doc_rows(row), ":warning: " + refusal))
        return "manage"
    docs = ctx.kb_docs()
    if not docs:
        ctx.warnings.append("no kb_doc_detail on this click: the Click recipe should fetch the "
                            "Drive file list for gc_console_kb_add to offer documents")
    ctx.show("Add a knowledge base", kb_add_form_blocks(ctx.key, {}, docs=docs))
    return "manage"


def handle_kb_add_save(ctx):
    """Create the knowledge base in the genie's folder, put it on the genie and remember it in
    the row (the same {id, name, about, use_when} the setup step keeps), so the manage card, the
    daily sync and Add documents see it. Documents that were picked are registered and handed to
    the recipe (call_kb_attach) exactly as Add documents does; kb_attach_result then shows the
    manage card. A bad answer, or a refusal by Workato, re-renders the form with the reason."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    refusal = kb_add_refusal(ctx, row)
    if refusal:
        ctx.show("Manage " + str(row.get("genie_name")),
                 manage_blocks(ctx.key, row, ctx.kb_doc_rows(row), ":warning: " + refusal))
        return "manage"
    state = ctx.click["state"]
    raw_name = _state(state, "gc_kb_name", "gc_kb_name_input").get("value")
    raw_description = _state(state, "gc_kb_description", "gc_kb_description_input").get("value")
    raw_when = _state(state, "gc_kb_when", "gc_kb_when_input").get("value")
    docs = ctx.kb_docs()
    picked = ctx.picked_docs(docs)
    entered = {"kb_name": raw_name, "kb_description": raw_description, "kb_when": raw_when,
               "kb_files": [d["file_id"] for d in picked]}

    name, name_error = check_kb_name(raw_name)
    description, description_error = check_kb_description(raw_description)
    when, when_error = check_kb_when(raw_when)
    errors = [e for e in (name_error, description_error, when_error) if e]
    if errors:
        message = " ".join(errors)
        ctx.rerender(message, kb_add_form_blocks(ctx.key, entered, message, docs))
        return "manage"

    try:
        kb = ctx.create_kb(row, name, kb_description(description, when))
    except StepError as exc:
        message = str(exc)
        ctx.rerender(message, kb_add_form_blocks(ctx.key, entered, message, docs))
        return "manage"
    kb = dict(kb, about=description, use_when=when)
    attach_error = ctx.attach_kb(row.get("id"), kb)
    outline = integra_state(row)
    ctx.save(row, {"forge_state": dict(outline, kb=kb)})     # saved first: the sync below reads it
    ctx.result.update({"kb_id": kb["id"], "kb_name": kb["name"]})
    # The genie only looks in a knowledge base on its own if its instructions say so. Only when it
    # is on the genie (telling it to use one it doesn't have would just confuse it).
    wrote, instructions_error = False, ""
    if not attach_error and kb_instructions_mode(ctx.input.get("kb_instructions")) == "on":
        instructions_error = ctx.update_genie_instructions(row.get("id"), kb)
        wrote = not instructions_error
    ctx.audit(row, "knowledge base added: {} ({}){}{}".format(
        _text(kb["name"], 60), kb["id"],
        "; Workato didn't put it on the genie: " + attach_error if attach_error else "",
        "; genie instructions updated" if wrote else
        "; genie instructions not updated: " + instructions_error if instructions_error else ""))
    note = ":white_check_mark: Knowledge base {} created and attached.".format(kb_link(kb))
    if wrote:
        note += " The genie's instructions now tell it to check it."
    if instructions_error:
        note += (" :warning: Couldn't update the genie's instructions: {}. Questions asked in Slack "
                 "still tell it to check the knowledge base; to put it in the instructions too, "
                 "edit them in <{}|Workato>.".format(instructions_error,
                                                     GENIE_URL.format(row.get("id"))))
    if attach_error:
        note = (":warning: Knowledge base {} was created but couldn't be attached to the genie: "
                "{}. Open <{}|the genie> and add it there.".format(
                    kb_link(kb), attach_error, GENIE_URL.format(row.get("id"))))
    if picked:
        ctx.save_docs(row, picked)
        shown = begin_resync(ctx, row, ctx.kb_doc_rows(row))
        ctx.done("{} *Knowledge base:* {} · {} · syncing {} document{}: {}".format(
            LOADING_EMOJI, kb_link(kb), "attached" if not attach_error else "not attached yet",
            len(shown), "" if len(shown) == 1 else "s",
            _names([{"id": d["file_id"], "name": d["file_name"]} for d in shown], 5)))
        return "manage"
    ctx.show("Manage " + str(row.get("genie_name")),
             manage_blocks(ctx.key, row, [], note + " It is empty: use *Add documents* to fill it."))
    return "manage"


def handle_desc(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    ctx.show("Edit the description",description_form_blocks(ctx.key, row.get("genie_purpose")))
    return "manage"


def handle_desc_save(ctx):
    """Check the new text and ask to confirm. The text waits in the row's forge_state."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    raw = _state(ctx.click["state"], "gc_purpose", "gc_purpose_input").get("value")
    purpose, error = check_purpose(raw)
    if error:
        ctx.show(error, description_form_blocks(ctx.key, raw, error))
        return "manage"
    if purpose == str(row.get("genie_purpose") or "").strip():
        ctx.show("Manage " + str(row.get("genie_name")), manage_blocks(
            ctx.key, row, ctx.kb_doc_rows(row), "The description is unchanged."))
        return "manage"
    ctx.save(row, {"forge_state": dict(integra_state(row), pending_purpose=purpose)})
    ctx.show("Apply this description?",
             description_confirm_blocks(ctx.key, row.get("genie_purpose"), purpose))
    return "manage"


def handle_desc_apply(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    outline = integra_state(row)
    purpose = outline.pop("pending_purpose", "")
    if not purpose:
        ctx.show("Manage " + str(row.get("genie_name")), manage_blocks(
            ctx.key, row, ctx.kb_doc_rows(row), ":warning: There was nothing waiting to apply."))
        return "manage"
    before = str(row.get("genie_purpose") or "")
    ctx.save(row, {"genie_purpose": purpose, "forge_state": outline})
    problem = ctx.update_genie_description(row.get("id"), purpose)
    ctx.audit(row, "description changed ({} -> {} characters){}".format(
        len(before), len(purpose), "; Workato refused the genie update: " + problem if problem else ""))
    note = ":white_check_mark: Description updated."
    if problem:
        note += " :warning: Saved here and sent with every question, but Workato didn't take it " \
                "on the genie itself: {}".format(problem)
    ctx.show("Manage " + str(row.get("genie_name")),
             manage_blocks(ctx.key, row, ctx.kb_doc_rows(row), note))
    return "manage"


def instr_context(ctx):
    """(row, text, segments) of the genie being edited: the manager is checked, the instructions are read live from Workato."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    if not MANAGE_INSTRUCTIONS:
        raise StepError("Editing the instructions from Slack is switched off.")
    if row.get("status") not in (STATUS_ACTIVE, STATUS_PAUSED) or not str(row.get("id") or "").startswith("gin-"):
        raise StepError("Confirm the genie before changing its instructions.")
    text, error = ctx.read_instructions(row.get("id"))
    if error:
        raise StepError("Couldn't read the genie's instructions from Workato: " + error)
    return row, text, split_instructions(text)


def show_instr_picker(ctx, segments, note="", error=""):
    ctx.show("Edit the job instructions", instr_picker_blocks(ctx.key, segments, note, error))
    return "manage"


def find_unit(segments, number, digest):
    """The index in `segments` of the part picked as number `number` when its text had hash `digest`, or None when it
    is no longer that part (someone changed it in Workato meanwhile)."""
    units = edit_units(segments)
    if not 0 <= number < len(units):
        return None
    index = units[number][0]
    return index if text_hash(segments[index]["text"]) == digest else None


def handle_instr(ctx):
    row, text, segments = instr_context(ctx)
    return show_instr_picker(ctx, segments)


def handle_instr_edit(ctx):
    row, text, segments = instr_context(ctx)
    chosen = _state(ctx.click["state"], "gc_instr_pick", "gc_instr_pick_select").get("selected_option") or {}
    value = str(chosen.get("value") or "")
    units = edit_units(segments)
    if not value.isdigit() or int(value) >= len(units):
        return show_instr_picker(ctx, segments, error="Pick a part first.")
    index, label = units[int(value)]
    ctx.show("Edit the job instructions", instr_form_blocks(
        ctx.key, int(value), label, segments[index]["text"], text_hash(segments[index]["text"])))
    return "manage"


def handle_instr_save(ctx):
    """Check the new text and ask to confirm. The text waits in the row's forge_state until Apply."""
    row, text, segments = instr_context(ctx)
    number, _, digest = ctx.click["arg"].partition("|")
    index = find_unit(segments, int(number), digest) if number.isdigit() else None
    if index is None:
        return show_instr_picker(ctx, segments, note=":warning: The instructions were changed in Workato while this form "
                                 "was open, so nothing was saved. Pick the part again.")
    label = dict(edit_units(segments))[index]
    typed = _state(ctx.click["state"], "gc_instr_text", "gc_instr_text_input").get("value")
    new, error = check_instruction_text(typed)
    if error:
        ctx.show(error, instr_form_blocks(ctx.key, int(number), label, str(typed or ""), digest, error))
        return "manage"
    old = segments[index]["text"]
    if new == old.strip():
        return show_instr_picker(ctx, segments, note="That part is unchanged.")
    outline = dict(integra_state(row), pending_instr={"unit": int(number), "digest": digest, "title": segments[index]["title"],
                                                      "new": new})
    if len(to_column(outline)) > COLUMN_LIMIT:
        raise StepError("That text is too big to hold while you confirm it. Shorten it and try again.")
    ctx.save(row, {"forge_state": outline})
    ctx.show("Apply this change?", instr_confirm_blocks(ctx.key, label, old, new))
    return "manage"


def read_back_text(ctx, title):
    """The text of the part called `title` as Workato returned it right after the write ("" when it is not there)."""
    segments = split_instructions(getattr(ctx, "read_back", "") or "")
    for index, _label in edit_units(segments):
        if segments[index]["title"] == title:
            return segments[index]["text"]
    return ""


def handle_instr_apply(ctx):
    row, text, segments = instr_context(ctx)
    outline = integra_state(row)
    pending = outline.pop("pending_instr", None)
    if not pending:
        return show_instr_picker(ctx, segments, note=":warning: There was nothing waiting to apply.")
    ctx.save(row, {"forge_state": outline})
    changed = ":warning: The instructions were changed in Workato while you were confirming, so nothing was saved. Start again."
    if pending.get("kind") == "sync":
        if text_hash(text) != pending.get("base"):
            return show_instr_picker(ctx, segments, note=changed)
        new_text, _notes = sync_sections(text, segments, pending.get("skills") or [], pending.get("kb") or {}, row.get("genie_name"))
        hunks = make_patch(text, new_text)
        if not hunks or apply_patch(text, hunks) != new_text or apply_patch(new_text, reverse_patch(hunks)) != text:
            return show_instr_picker(ctx, segments, note=":warning: Nothing to change, or the change could not be worked out exactly. Nothing was saved.")
        title, old, shown = SKILLS_TITLE, "", ""
        after = split_instructions(new_text)
        title = next((after[i]["title"] for i, _l in edit_units(after) if section_kind(after[i]["title"]) == "skills"), SKILLS_TITLE)
        extra = {"instr": {"kind": "sync", "title": title, "patch": hunks}}
        what = "job instructions: skills and knowledge parts updated ({} changed line groups)".format(len(hunks))
    elif pending.get("kind") == "section":
        if text_hash(text) != pending.get("base"):
            return show_instr_picker(ctx, segments, note=changed)
        new_text, inserted = insert_section_text(text, segments, pending["heading"], pending["text"])
        title, old, shown = pending["heading"], "", pending["text"]
        extra = {"instr": {"kind": "section", "title": title, "ins": inserted}}
        what = "job instructions: new section {} ({} characters)".format(_text(title, 60), len(shown))
    else:
        index = find_unit(segments, int(pending.get("unit", -1)), pending.get("digest"))
        if index is None:
            return show_instr_picker(ctx, segments, note=changed)
        old = segments[index]["text"]
        new_text = with_segment_text(segments, index, pending["new"])
        title, shown = pending.get("title") or "The part", pending["new"]
        extra = {"instr": {"unit": pending["unit"], "title": pending.get("title"), "old": old, "new": pending["new"]}}
        what = "job instructions changed: {} ({} -> {} characters)".format(_text(pending.get("title"), 60), len(old), len(pending["new"]))
    problem = ctx.write_instructions(row.get("id"), new_text, text)
    if problem:
        return show_instr_picker(ctx, segments, error="Workato didn't take the change: " + problem)
    audit_key = ctx.audit(row, what, extra)
    fresh = split_instructions(getattr(ctx, "read_back", "") or new_text)
    seen = read_back_text(ctx, title)
    ctx.show("Edit the job instructions", instr_picker_blocks(
        ctx.key, fresh, ":white_check_mark: *{}* {} in Workato and read back from it.{}".format(
            _text(title, 80), "added" if pending.get("kind") == "section" else "updated",
            "" if audit_key else " :warning: It could not be logged, so there is no Restore previous button.")))
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text":
               ":memo: <@{}> {} *{}* in the job instructions of {}.".format(
                   ctx.click["user_id"], "added" if pending.get("kind") == "section" else "changed", _text(title, 80), row.get("genie_name"))}},
              {"type": "section", "text": {"type": "mrkdwn", "text": "*Read back from Workato just now*\n```{}```".format(
                  _text(_unfence(seen or shown), 1500))}}]
    if audit_key:
        blocks.append({"type": "actions", "elements": [_plain_button(
            ACTION_INSTR_RESTORE, "{}|{}".format(ctx.key, audit_key), "Restore previous")]})
    ctx.slack.post(ctx.click["channel"], ctx.click["thread_ts"] or ctx.click["message_ts"], "Job instructions changed", blocks)
    return "manage"


def handle_instr_sync(ctx):
    """Preview: the skills part (and the knowledge-base part) built from what is attached to the genie."""
    row, text, segments = instr_context(ctx)
    raw, error = ctx.attached_skills(row.get("id"))
    if error:
        return show_instr_picker(ctx, segments, error="Couldn't read the genie's skills from Workato: " + error)
    skills = skill_display(raw, row.get("genie_name"))
    kb = {k: v for k, v in (integra_state(row).get("kb") or {}).items() if k in ("id", "name", "about", "use_when")}
    new_text, notes = sync_sections(text, segments, skills, kb, row.get("genie_name"))
    if new_text == text:
        return show_instr_picker(ctx, segments, note=":white_check_mark: Nothing to change. " + " ".join(notes))
    outline = dict(integra_state(row), pending_instr={"kind": "sync", "base": text_hash(text), "skills": skills, "kb": kb})
    outline.pop("pending_instr_new", None)
    if len(to_column(outline)) > COLUMN_LIMIT:
        raise StepError("The genie has too many skills to hold while you confirm. Update the skills part by hand instead.")
    ctx.save(row, {"forge_state": outline})
    after = split_instructions(new_text)
    preview = next((after[i]["text"] for i, _l in edit_units(after) if section_kind(after[i]["title"]) == "skills"), "")
    ctx.show("Apply this change?", instr_sync_blocks(ctx.key, notes, preview))
    return "manage"


def handle_instr_add(ctx):
    row, text, segments = instr_context(ctx)
    ctx.show("Add to the job instructions", instr_add_form_blocks(ctx.key))
    return "manage"


def handle_instr_add_save(ctx):
    """The typed text: suggest where it goes. The text waits in the row's forge_state until the place is chosen."""
    row, text, segments = instr_context(ctx)
    typed = _state(ctx.click["state"], "gc_instr_new", "gc_instr_new_input").get("value")
    added, error = check_instruction_text(typed)
    if error:
        ctx.show(error, instr_add_form_blocks(ctx.key, str(typed or ""), error))
        return "manage"
    outline = dict(integra_state(row), pending_instr_new={"text": added})
    outline.pop("pending_instr", None)
    if len(to_column(outline)) > COLUMN_LIMIT:
        raise StepError("That text is too big to hold while you choose where it goes. Shorten it and try again.")
    ctx.save(row, {"forge_state": outline})
    ctx.show("Where should this go?", instr_place_blocks(ctx.key, segments, suggest_placement(segments, added), added))
    return "manage"


def handle_instr_place(ctx):
    """The chosen place: build the change (an addition to a part, or a new section) and ask to confirm."""
    row, text, segments = instr_context(ctx)
    outline = integra_state(row)
    added = str((outline.get("pending_instr_new") or {}).get("text") or "")
    if not added:
        return show_instr_picker(ctx, segments, note=":warning: There was nothing waiting. Use *Add something new* again.")
    chosen = (_state(ctx.click["state"], "gc_instr_where", "gc_instr_where_select").get("selected_option") or {}).get("value")
    typed_heading = _state(ctx.click["state"], "gc_instr_heading", "gc_instr_heading_input").get("value")
    placement = suggest_placement(segments, added)
    if str(chosen or "") == "new" or (chosen is None and placement["mode"] == "new"):
        heading, error = check_heading(typed_heading or placement["heading"], segments)
        if error:
            ctx.show(error, instr_place_blocks(ctx.key, segments, dict(placement, mode="new", reason=error), added, error))
            return "manage"
        pending = {"kind": "section", "heading": heading, "text": added, "base": text_hash(text)}
        label, old, new = "New section: " + heading, "(a new section)", "# {}\n{}".format(heading, added)
    else:
        units = edit_units(segments)
        number = int(chosen) if str(chosen or "").isdigit() else (placement["unit"] if placement["unit"] is not None else -1)
        if not 0 <= number < len(units):
            return show_instr_picker(ctx, segments, error="Pick a place first.")
        index, unit_label = units[number]
        before = segments[index]["text"]
        merged = append_to_part(before, added)
        tail = lambda value: ("\u2026 " + value[-600:]) if len(value) > 600 else value
        pending = {"unit": number, "digest": text_hash(before), "title": segments[index]["title"], "new": merged}
        label, old, new = "Add to: " + _text(segments[index]["title"], 80), tail(before), tail(merged)
    outline.pop("pending_instr_new", None)
    outline["pending_instr"] = pending
    if len(to_column(outline)) > COLUMN_LIMIT:
        raise StepError("That change is too big to hold while you confirm it. Shorten the text and try again.")
    ctx.save(row, {"forge_state": outline})
    ctx.show("Apply this change?", instr_confirm_blocks(ctx.key, label, old, new))
    return "manage"


def handle_instr_restore(ctx):
    """Put a part back as it was before a change, when it still reads as that change left it. The reply replaces the
    "Restore previous" message with a plain note (it is not the editor card)."""
    row, text, segments = instr_context(ctx)
    audit_key = ctx.click["arg"]

    def say(note):
        ctx.show("Instructions", done_blocks(note))
        return "manage"

    logged = ctx.load(audit_key, required=False) if audit_key.startswith("audit:") else None
    try:
        content = json.loads((logged or {}).get("forge_state") or "{}")
    except ValueError:
        content = {}
    change = content.get("instr") or {}
    if content.get("genie") != row.get("record_key") or not change:
        return say(":warning: That change isn't in the log, so it can't be put back from here.")
    if change.get("kind") == "sync":
        undone = apply_patch(text, reverse_patch(change.get("patch") or []))
        if undone is None or not change.get("patch"):
            return say(":warning: The instructions no longer read as that update left them (they were edited since), so nothing was changed.")
        problem = ctx.write_instructions(row.get("id"), undone, text)
        if problem:
            return say(":warning: Workato didn't take the change: " + problem)
        ctx.audit(row, "job instructions: skills and knowledge update undone")
        return say(":white_check_mark: The skills and knowledge update is undone, by <@{}>, and Workato's text was read back.".format(ctx.click["user_id"]))
    if change.get("kind") == "section":
        ins = str(change.get("ins") or "")
        if not ins or text.count(ins) != 1:
            return say(":warning: That section no longer reads as it was added (it was removed or edited since), so nothing was changed.")
        problem = ctx.write_instructions(row.get("id"), text.replace(ins, "", 1), text)
        if problem:
            return say(":warning: Workato didn't take the change: " + problem)
        ctx.audit(row, "job instructions: section removed again: {}".format(_text(change.get("title"), 60)))
        return say(":white_check_mark: The new section *{}* is gone again, by <@{}>, and Workato's text was read back.".format(
            _text(change.get("title") or "", 80), ctx.click["user_id"]))
    index = find_unit(segments, int(change.get("unit", -1)), text_hash(change.get("new", "")))
    if index is None:
        return say(":warning: That part no longer reads as that change left it (it was put back or edited since), so "
                   "nothing was changed.")
    problem = ctx.write_instructions(row.get("id"), with_segment_text(segments, index, change["old"]), text)
    if problem:
        return say(":warning: Workato didn't take the change: " + problem)
    ctx.audit(row, "instructions restored: {}".format(_text(change.get("title"), 60)))
    return say(":white_check_mark: *{}* is back as it was, by <@{}>. Open *Edit job instructions* on the Manage card for more "
               "changes.".format(_text(change.get("title") or "The part", 80), ctx.click["user_id"]))


def handle_instr_file(ctx):
    """The whole instructions as a file in the thread (needs the Slack scope files:write)."""
    row, text, segments = instr_context(ctx)
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", str(row.get("invoke_keyword") or row.get("genie_name") or "genie")).strip("-")
    problem = ctx.slack.upload_file(ctx.click["channel"], ctx.click["thread_ts"] or ctx.click["message_ts"],
                                    "{}-instructions.md".format(name or "genie"), text,
                                    "{} instructions".format(row.get("genie_name") or "Genie"),
                                    "The genie's instructions as they are in Workato now ({:,} characters).".format(len(text)))
    note = (":paperclip: The full instructions are attached in this thread." if not problem else
            ":warning: Slack wouldn't take the file ({}). The app needs the `files:write` permission. You can still edit "
            "any part here.".format(_text(problem, 120)))
    return show_instr_picker(ctx, segments, note=note)


def handle_connections_pick(ctx):
    """Continue on the "Which connections?" card: the chosen connection of each app is kept and
    sent to Integra with every skill, then the build goes on where the plan left it (the skills
    picker, or straight to building)."""
    row = ctx.load(ctx.click["key"])
    state = integra_state(row)
    if not state.get("connecting"):
        ctx.warnings.append("no connections waiting to be picked: duplicate click ignored")
        return "build"
    chosen = dict(state.get("connections") or {})
    for block in ctx.click["blocks"]:
        block_id = str(block.get("block_id") or "")
        if not block_id.startswith("gc_conn_"):
            continue
        picked = (_state(ctx.click["state"], block_id, "gc_conn_select").get("selected_option")
                  or (block.get("element") or {}).get("initial_option") or {})
        if picked.get("value"):
            chosen[block_id[len("gc_conn_"):]] = {"id": picked["value"],
                                                  "name": (picked.get("text") or {}).get("text") or ""}
    state.pop("connecting", None)
    state["connections"] = chosen
    ctx.save(row, {"forge_state": state})
    ctx.done(":electric_plug: *Connections:* " + "; ".join(
        "{} → {}".format(provider_label(p), _text(c.get("name") or c.get("id"), 50))
        for p, c in sorted(chosen.items())))
    if state.pop("skills_picked", None):
        ctx.save(row, {"forge_state": state})          # the skills were picked first (connections = auto)
        ctx.post_building_card(row, state)
    elif state.get("add_to") or skill_mode(state) == SKILLS_PICK:
        state["choosing"] = True
        ctx.save(row, {"forge_state": state})
        ctx.post("Pick the skills to build", skills_pick_blocks(
            ctx.key, plan_entries(state), "Which skills should Integra build?",
            ACTION_SKILLS_PICK, "Build selected skills", cancel=True, skip=not state.get("add_to")))
    else:
        ctx.post_building_card(row, state)
    return "build"


def handle_skills_pick(ctx):
    """Build selected skills: leave out the planned skills that weren't ticked, then carry on
    with the build (a new building card, and the first skill's job for the recipe's loop)."""
    row = ctx.load(ctx.click["key"])
    state = integra_state(row)
    if not state.get("choosing"):
        ctx.warnings.append("no skills waiting to be picked: duplicate click ignored")
        return "build"
    chosen = [i for i in picked_values(ctx) if i < len(state.get("plan") or [])]
    if not chosen:
        ctx.rerender("Pick at least one skill.", skills_pick_blocks(
            ctx.key, plan_entries(state), "Which skills should Integra build?", ACTION_SKILLS_PICK,
            "Build selected skills", "Pick at least one skill, or choose No skills.", cancel=True,
            skip=not state.get("add_to")))
        return "build"
    for index, entry in enumerate(state["plan"]):
        if index not in chosen:
            entry["state"] = "skipped"
    state.pop("choosing", None)
    state.update({"job": JOB_SKILL, "next": chosen[0]})
    ask = []
    if state.pop("conn_after_pick", None):
        # auto: only now are the skills known, so only their apps get a connection (and a question on a tie)
        ask = ctx.resolve_connections(row, state, state.get("conn_mode") if state.get("conn_mode") in ("auto", "quiet")
                                      else "auto", plan_apps([state["plan"][i] for i in chosen]))
        if ask:
            state.update({"connecting": True, "skills_picked": True})
    ctx.save(row, {"forge_state": state})
    ctx.done(":white_check_mark: Building {} skill{}: {}".format(
        len(chosen), "" if len(chosen) == 1 else "s",
        ", ".join(_text(state["plan"][i]["name"], 50) for i in chosen)))
    if ask:
        ctx.post("Which connections?", connections_blocks(ctx.key, ask))
        return "build"
    ctx.post_building_card(row, state)
    return "build"


def handle_skills_none(ctx):
    """No skills: every planned skill is left out and the build goes straight to creating the
    genie. (Only offered for a new genie: adding skills to a live one has Cancel.)"""
    row = ctx.load(ctx.click["key"])
    state = integra_state(row)
    if not state.get("choosing") or state.get("add_to"):
        ctx.warnings.append("no skills waiting to be picked: duplicate click ignored")
        return "build"
    for entry in state.get("plan") or []:
        entry["state"] = "skipped"
    state.pop("choosing", None)
    state.update({"job": JOB_GENIE, "next": len(state.get("plan") or []),
                  "skill_mode": SKILLS_NONE})       # also keeps the shared analyst skill off
    ctx.save(row, {"forge_state": state})
    ctx.done(":white_check_mark: No skills: creating the genie without any.")
    ctx.post_building_card(row, state)
    return "build"


def added_notice(built, missed, not_started):
    """What the person who asked for the skills is told when the run ends. "Switched on" is said
    only of skills that were built and whose recipes started."""
    if not built:
        return ("No new skills were added: Integra couldn't build {}. The reason is above.".format(
            "it" if missed == 1 else "them") if missed else "No new skills were added.")
    total = built + missed
    lead = "{} of {} new skills".format(built, total) if missed else "Your new skills"
    verb = "is" if missed and built == 1 else "are"
    if not_started:
        return "{} {} on the genie, but not everything could be switched on. See above.".format(lead, verb)
    rest = " The rest couldn't be built: see above." if missed else ""
    return "{} {} on the genie and switched on.{}".format(lead, verb, rest)


def finish_add(ctx, row, state, built):
    """The last Integra job of an "add skills" run: the genie has them. Put them on the genie's own
    row, start their recipes, and close this run's row. (`row` is the run's own row.)"""
    genie = ctx.load(state["add_to"], required=False)
    if not genie:
        raise StepError("The genie these skills were for is no longer in the table.")
    outline = integra_state(genie)
    outline.pop("adding", None)
    existing = _load_list(genie.get("skills"))
    existing_handles = {skill.get("handle") for skill in existing}
    ctx.save(genie, {"skills": existing + [s for s in built if s.get("handle") not in existing_handles],
                     "forge_state": outline})
    started, failed = ctx.start_recipes(built)
    note = renamed_note(state)
    forget_build(state)
    ctx.save(row, {"status": STATUS_ADD_DONE, "skills": built, "forge_state": state})
    ctx.audit(genie, "skills added: {}".format(
        ", ".join(_text(s.get("name"), 40) for s in built) or "none"))
    missed = [e for e in wanted(state) if e.get("state") == "failed"]
    if built:
        text = ":white_check_mark: Added {} skill{} to *{}*: {}.".format(
            len(built), "" if len(built) == 1 else "s", genie.get("genie_name"),
            ", ".join(_text(s.get("name"), 50) for s in built))
    else:
        text = "{} No new skills were added to *{}*.".format(
            ":x:" if missed else ":information_source:", genie.get("genie_name"))
    if missed:
        text += not_built_note(missed, fail_detail_mode(ctx.input.get("fail_detail")) == "on", 50)
    text += note
    if failed:
        text += "\n:warning: Couldn't start the recipe of {}: start {} in Workato.".format(
            ", ".join(failed), "it" if len(failed) == 1 else "them")
    ctx.result.update({"genie_handle": row.get("id"), "skills_count": len(built),
                       "recipes_started": started})
    ctx.done(text)
    ctx.notify_creator(row, added_notice(len(built), len(missed), failed))
    clean_up_setup(ctx, ctx.key, row)               # the skills are on the genie: this run's rows go


GENIE_GONE_NOTE = (":warning: The genie behind *{name}* ({id}) no longer exists in Workato: it was deleted there. "
                   "Skills cannot be added to it. Delete it here (*Delete genie*) to free its keyword, or type "
                   "`recipeconfig` to set it up again.")


def genie_gone(ctx, row):
    """True only when Workato answers that this row's genie does not exist (404). Any other answer, or no token,
    is not taken as gone: a passing error must not block anything."""
    genie_id = str(row.get("id") or "")
    token = getattr(ctx, "workato_token", "")
    if not genie_id.startswith("gin-") or not token:
        return False
    _body, error = _request(GENIE_API_URL.format(genie_id), _workato_headers(token))
    return bool(error) and bool(re.search(r"\b404\b|not found", str(error), re.I))


def handle_skills_add(ctx):
    """Add skills: Integra reads the project again, plans the skills this genie doesn't have, the
    person picks, Integra builds and attaches them. The run lives in a row of its own (a copy of
    the genie's setup) so the genie's row, and the answers it gives, are untouched meanwhile."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    outline = integra_state(row)
    if outline.get("projects_updated") and not _load_list(row.get("workato_projects")):
        return show_manage(ctx, row, ":warning: Add a project before asking Integra to build lookup skills.")
    if genie_gone(ctx, row):
        # 2026-12-08 live: the genie had been deleted in Workato; the run built its skills and then failed 10 times
        return show_manage(ctx, row, GENIE_GONE_NOTE.format(name=row.get("genie_name"), id=row.get("id")))
    # One run at a time. Asked of the run's own row, not of a timestamp kept here: a run that
    # finished, found nothing, failed or was cancelled no longer counts, whatever it left behind.
    run = ctx.load(outline.get("adding"), required=False) if outline.get("adding") else None
    age = _minutes_since((run or {}).get("updated_at"))
    if run and run.get("status") == STATUS_BUILDING and age is not None \
            and age < BUILDING_FRESH_MINUTES:
        waiting = integra_state(run).get("choosing")
        ctx.show("Manage " + str(row.get("genie_name")), manage_blocks(
            ctx.key, row, ctx.kb_doc_rows(row),
            ":point_up: Skills are waiting for you in the picker posted earlier in this thread. "
            "Pick from it, or press *Cancel* there, then try again." if waiting else
            ":hourglass: Integra is already looking for skills to add. Wait for it to finish, "
            "then try again."))
        return "manage"
    if row.get("status") != STATUS_ACTIVE or not str(row.get("id") or "").startswith("gin-"):
        ctx.show("Manage " + str(row.get("genie_name")), manage_blocks(
            ctx.key, row, ctx.kb_doc_rows(row), ":warning: Skills can only be added to a genie "
            "that is live."))
        return "manage"
    stamp = "add" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    run_key = DRAFT_PREFIX + stamp
    copied = ("genie_name", "invoke_keyword", "channel", "workato_projects", "recipes",
              "lookup_tables", "data_tables", "persona", "genie_purpose", "id", "project_owner",
              "other_assets", "creator_name", "creator_email")
    fields = {name: row.get(name) for name in copied}
    fields.update({
        "record_type": RECORD_TYPE, "record_key": run_key, "setup_thread_ts": stamp,
        "creator_id": ctx.click["user_id"], "created_at": now_iso(), "status": STATUS_BUILDING,
        "forge_state": {"add_to": row.get("record_key"), "skill_mode": SKILLS_PICK,
                        "existing": [s.get("name") for s in _load_list(row.get("skills"))]}})
    ctx.save(None, fields)
    ctx.save(row, {"forge_state": dict(outline, adding=run_key, adding_at=now_iso())})
    ctx.key = run_key
    ctx.start_integra(ctx.load(run_key), fresh=False)
    # No spinner here: nothing edits this line again (the building card below carries the progress)
    ctx.done(":mag: *Skills:* asked Integra to look for new skills for *{}*. Progress is below."
             .format(row.get("genie_name")))
    return "build"


def handle_skills_remove(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    skills = _load_list(row.get("skills"))
    if not skills:
        ctx.show("Manage " + str(row.get("genie_name")), manage_blocks(
            ctx.key, row, ctx.kb_doc_rows(row), ":warning: This genie has no skills built here."))
        return "manage"
    ctx.show("Remove skills", skills_pick_blocks(
        ctx.key, [(str(i), s.get("name") or s.get("handle") or "skill", "")
                  for i, s in enumerate(skills)],
        "Which skills should be removed from {}?".format(row.get("genie_name")),
        ACTION_SKILLS_REMOVE_APPLY, "Remove selected skills", back=True))
    return "manage"


def handle_skills_remove_apply(ctx):
    """Detach the ticked skills from the genie, stop their recipes and forget them here."""
    row = ctx.load(ctx.click["key"])
    ctx.require_manager(row)
    skills = _load_list(row.get("skills"))
    chosen = [i for i in picked_values(ctx) if i < len(skills)]
    if not chosen:
        ctx.show("Remove skills", skills_pick_blocks(
            ctx.key, [(str(i), s.get("name") or s.get("handle") or "skill", "")
                      for i, s in enumerate(skills)],
            "Which skills should be removed from {}?".format(row.get("genie_name")),
            ACTION_SKILLS_REMOVE_APPLY, "Remove selected skills", "Pick at least one skill.",
            back=True))
        return "manage"
    removed, failed = ctx.detach_skills(row.get("id"), [skills[i] for i in chosen])
    gone = {id(s) for s in removed}
    ctx.save(row, {"skills": [s for s in skills if id(s) not in gone]})
    ctx.stop_recipes(removed)
    names = ", ".join(_text(s.get("name"), 40) for s in removed)
    if removed:
        ctx.audit(row, "skills removed: " + names)
    note = ":white_check_mark: Removed {}.".format(names) if removed else ""
    if failed:
        note += " :warning: Couldn't remove {}.".format(
            ", ".join("{} ({})".format(_text(s.get("name"), 40), why) for s, why in failed))
    if removed:
        note += (" The genie's instructions still mention them by name; edit those in Workato if "
                 "you want the text to match.")
    ctx.show("Manage " + str(row.get("genie_name")),
             manage_blocks(ctx.key, row, ctx.kb_doc_rows(row), note.strip()))
    return "manage"


def show_manage(ctx, row, note=""):
    ctx.show("Manage " + str(row.get("genie_name")),
             manage_blocks(ctx.key, row, ctx.kb_doc_rows(row), note))
    return "manage"


def handle_pause(ctx):
    """Pause genie: it stays here, with its skills and knowledge base, but stops answering
    (the responder only answers a row whose status is active). Resume undoes it."""
    row = ctx.load(ctx.click["key"])
    ctx.require_creator(row)
    if row.get("status") == STATUS_PAUSED:
        return show_manage(ctx, row, "It is already paused.")
    if row.get("status") != STATUS_ACTIVE:
        return show_manage(ctx, row, ":warning: Only a live genie can be paused.")
    ctx.save(row, {"status": STATUS_PAUSED})
    ctx.audit(row, "genie paused")
    return show_manage(ctx, row, ":double_vertical_bar: Paused in all its Slack channels. "
                                 "Click *Resume genie* to turn it back on.")


def handle_resume(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.require_creator(row)
    if row.get("status") == STATUS_ACTIVE:
        return show_manage(ctx, row, "It is already answering.")
    if row.get("status") != STATUS_PAUSED:
        return show_manage(ctx, row, ":warning: Only a paused genie can be resumed.")
    ctx.save(row, {"status": STATUS_ACTIVE})
    ctx.audit(row, "genie resumed")
    return show_manage(ctx, row, ":white_check_mark: Resumed. Type `{}` in any of its Slack channels."
                       .format(row.get("invoke_keyword")))


def handle_delete(ctx):
    """Delete genie, step one: ask. Nothing changes until Yes, delete it."""
    row = ctx.load(ctx.click["key"])
    ctx.require_creator(row)
    if row.get("status") not in (STATUS_ACTIVE, STATUS_PAUSED):
        return show_manage(ctx, row, ":warning: Only a live or paused genie can be deleted.")
    ctx.show("Delete " + str(row.get("genie_name")) + "?", delete_confirm_blocks(ctx.key, row))
    return "manage"


def handle_delete_apply(ctx):
    """Delete genie, step two: delete the genie's row from the data table (a hard delete of
    the row only). Nothing in Workato is touched: the genie and its skill recipes stay where
    they are, to be removed later by hand. With its row gone the responder finds no genie for
    the keyword, so it stops answering, and the keyword is free to be used again. The audit row
    stays as the record of who deleted it."""
    row = ctx.load(ctx.click["key"])
    ctx.require_creator(row)
    if row.get("status") not in (STATUS_ACTIVE, STATUS_PAUSED):
        return show_manage(ctx, row, ":warning: Only a live or paused genie can be deleted.")
    name = str(row.get("genie_name") or "")
    ctx.audit(row, "genie row deleted from the table (genie {} left in Workato)".format(
        row.get("id") or "-"))
    ctx.delete_row(row)
    ctx.done(":wastebasket: *{}* is deleted from all its Slack channels. Its genie and skills "
             "are still in Workato until you remove them there.".format(name))
    return "cancelled"


def handle_kb_skip(ctx):
    row = ctx.load(ctx.click["key"])
    step = already_running(ctx, row)
    if step:
        return step
    outline = integra_state(row)
    made = outline.pop("kb", None)
    if made:
        # Skip is the latest answer: don't attach one an earlier, failed click made.
        ctx.warnings.append("skipped, but an earlier click made knowledge base {}: it is "
                            "not attached".format(made.get("id")))
    ctx.save(row, {"forge_state": outline, "status": STATUS_KB})
    ctx.start_integra(row, fresh=True)
    ctx.done(":fast_forward: *Knowledge base:* skipped")
    return "build"


def handle_integra_retry(ctx):
    """Try again: resume at the job that failed; nothing done so far is redone."""
    row = ctx.load(ctx.click["key"])
    if row.get("status") != STATUS_BUILD_FAILED:
        if row.get("status") != STATUS_BUILDING or already_running(ctx, row, (STATUS_BUILDING,)):
            return "build"
    ctx.start_integra(row, fresh=False)
    ctx.done(":arrows_counterclockwise: Asked Integra to carry on from where it stopped.")
    return "build"


PY_PENDING = "py_pending"


def forget_skill(state, index):
    """A skill is recorded: the notes that were only for building it can go (the table column is small)."""
    state["py_tried"] = [i for i in state.get("py_tried") or [] if i != index]
    state["names_checked"] = [i for i in state.get("names_checked") or [] if i != index]
    for key in ("py_why", "py_ckpt"):
        if isinstance(state.get(key), dict):
            state[key].pop(str(index), None)
    if (state.get("py_ckpt") or {}).get("index") == index:
        state.pop("py_ckpt", None)
    for key in ("py_tried", "names_checked", "py_why"):
        if not state.get(key):
            state.pop(key, None)


def forget_build(state):
    """The build is over: nothing that was only for building it stays in the genie's row."""
    for key in ("py_tried", "names_checked", "py_why", "py_ckpt", "genie_name_checked", "renamed", "renamed_more",
                "names_unchecked", PY_PENDING):
        state.pop(key, None)


# When Python cannot build a skill (an action it cannot pick, an input it cannot place, no record ID to test), the
# console does not hand the skill over blind: Integra gets a text-only `fix_skill` job with the error and what the
# connector showed (its read actions, the action tried, that action's input fields and outputs, what the project's
# recipes do with the record) and answers ONE corrected plan entry; Python then builds (and tests) it again. Up to
# SKILL_REPAIR_ROUNDS rounds per skill, then the old hand-over. Text-only: the job needs no tool, so the missing-tools
# trouble cannot hit it. The `skill_repair` input = on | off, blank = on; off = hand over at once, as before.
SKILL_REPAIR_MODES = ("on", "off")
SKILL_REPAIR_DEFAULT = "on"
SKILL_REPAIR_ROUNDS = 3
FIX_TRIES = 2                   # Integra answers per round that may come back unusable before the round is given up
FIX_PART_CHARS = 8500           # what the repair facts may take in their part row (a column holds 10,000)
JOB_FIX = "fix_skill"           # the job named in the task; the outline stays on build_skill meanwhile
# failures a better plan cannot fix: the connection, not the plan, is the trouble (a person has to act)
NOT_A_PLAN_PROBLEM = re.compile(r"out of time", re.I)     # connection trouble is repaired too: Integra may pick another
FIX_HISTORY_MAX = 10
FIX_NOTE = ("Python could not build this skill; the error and what the connector shows are below. Using ONLY these facts "
            "(no tool calls), answer plan_json = a list with ONE corrected entry, the same name: `action` = one of "
            "connector_actions (read only); each input's `field` = one of action_input_fields (rename, add or drop "
            "inputs, at most 3, one key per input: the record's ID and/or a number, name or email); `object_field` and "
            "`object` when the action has an object or record-type picker; `found_field` = the output that holds the "
            "record's own ID (one of action_outputs). Keep `returns`. Never invent an action or field name that is not "
            "in the lists. If no read-only action can look this record up, status failed with the reason in error.")


def skill_repair_mode(value):
    """"on" or "off": the `skill_repair` input, blank = SKILL_REPAIR_DEFAULT."""
    value = str(value or "").strip().lower()
    return value if value in SKILL_REPAIR_MODES else SKILL_REPAIR_DEFAULT


def fit_facts(content, limit=FIX_PART_CHARS):
    """content with its longest lists shortened until it fits a part row (the oldest errors go first)."""
    content = deepcopy(content)
    while len(to_column(content)) > limit and len(content.get("history") or []) > 3:
        content["history"] = content["history"][1:]
    while len(to_column(content)) > limit:
        lists = [(k, v) for k, v in (content.get("facts") or {}).items() if isinstance(v, list) and len(v) > 5]
        if not lists:
            content["error"] = _text(content.get("error") or "", 300)
            break
        key, longest = max(lists, key=lambda kv: len(json.dumps(kv[1])))
        content["facts"][key] = longest[:max(5, len(longest) * 2 // 3)]
    return content


def start_repair(ctx, row, state, index, spec, error, facts, mcp=None):
    """Put skill `index` up for an AI repair when skill_repair is on and it has rounds left. True when it was."""
    if skill_repair_mode((getattr(ctx, "input", None) or {}).get("skill_repair")) != "on" \
            or NOT_A_PLAN_PROBLEM.search(str(error or "")):
        return False
    rounds = dict(state.get("fix_rounds") or {})
    done = int(rounds.get(str(index)) or 0)
    if done >= SKILL_REPAIR_ROUNDS:
        return False
    facts = dict(facts or {})
    connector = str(spec.get("connector") or spec.get("connection_provider") or "").strip()
    if not facts.get("actions") and mcp is not None and connector:
        try:                                         # the failure came before the actions were listed this call
            ops = parse_operations(mcp.call("recipe_builder_list_connector_operations", connectors=[connector],
                                            limit=100))["actions"]
            facts["actions"] = ["{}: {}".format(n, t) for n, t in ops
                                if READ_ONLY_WORDS.search("{} {}".format(n.replace("_", " "), t))
                                and not NOT_READ_ONLY.search("{} {}".format(n.replace("_", " "), t))][:60]
        except Exception:                                                         # noqa: BLE001
            pass
    key = "{}|{}".format(connector.lower(), str(spec.get("object") or "").strip().lower())
    facts["project_read_action"] = (state.get("project_reads") or {}).get(key) or ""
    facts["project_fields"] = ((state.get("project_fields") or {}).get(key) or [])[:60]
    facts["project_settings"] = (state.get("project_settings") or {}).get(key) or {}
    facts["project_filters"] = (state.get("project_filters") or {}).get(key) or []
    facts["object_candidates"] = list(facts.get("object_candidates") or [])[:12]
    used = spec.get("connection_id") or ((state.get("connections") or {}).get(connector) or {}).get("id")
    facts["connection_used"] = str(used or "")
    token = getattr(ctx, "workato_token", "")
    if token and connector:                          # Integra may switch to another working connection
        try:
            listed = list_connections(token, [])
            facts["working_connections"] = [{"id": c["id"], "name": c["name"]} for c in listed.get(connector.lower(), [])
                                            if c.get("ok")][:20]
        except Exception:                                                         # noqa: BLE001
            pass
    try:
        before = ctx.part("f{}".format(index)) or {}
    except Exception:                                                             # noqa: BLE001
        before = {}
    history = list(before.get("history") or [])[-FIX_HISTORY_MAX + 1:]
    history.append({"round": done + 1, "by": "python", "error": _text(" ".join(str(error).split()), 400),
                    "spec_tried": {k: spec.get(k) for k in ("action", "object", "found_field", "connection_id") if spec.get(k)}})
    try:
        ctx.save_part("f{}".format(index), {"status": "fixing"},
                      fit_facts({"error": _text(" ".join(str(error).split()), 600), "facts": facts, "history": history}))
    except Exception as exc:                                                      # noqa: BLE001
        ctx.warnings.append("could not keep the repair facts: " + _text(str(exc), 120))
        return False
    rounds[str(index)] = done + 1
    state["fix_rounds"] = rounds
    state["fixing"] = {"index": index, "round": done + 1, "tries": 0}
    return True


def fixed_spec(spec, raw):
    """The corrected plan entry from Integra's fix_skill answer, merged onto the old one; None when it holds none
    that can be built (no entry, or no plain input)."""
    entries = _integra_plan(raw)
    if not entries:
        return None
    same = [e for e in entries if str(e.get("name") or "").strip().lower() == str(spec.get("name") or "").strip().lower()]
    entry = (same or entries)[0]
    fixed = dict(spec)
    for key in ("action", "object", "object_field", "lookup", "found_field", "inputs", "connector",
                "connection_provider", "description", "connection_id"):
        if entry.get(key) not in (None, "", [], {}):
            fixed[key] = entry[key]
    if entry.get("returns") or entry.get("outputs"):
        fixed["returns"] = plan_returns(entry).get("returns") or spec.get("returns")
    if not plain_inputs(fixed.get("inputs")):
        return None
    fixed["name"] = spec.get("name") or entry.get("name")
    return fixed


def integra_fix_task(base_task, spec, fix, fixing):
    """The fix_skill task: the build_skill task with its <forge_job> block swapped for the repair job."""
    facts = (fix or {}).get("facts") or {}
    lines = ["job: " + JOB_FIX, "note: " + FIX_NOTE,
             "round: {} of {}".format(fixing.get("round", 1), SKILL_REPAIR_ROUNDS),
             "skill_spec: " + json.dumps(bound(spec), ensure_ascii=False, separators=(",", ":")),
             "python_error: " + str((fix or {}).get("error") or ""),
             "all_errors_so_far: " + json.dumps((fix or {}).get("history") or [], ensure_ascii=False, separators=(",", ":"))]
    for key in ("action", "actions", "input_fields", "outputs", "project_read_action", "project_fields",
                "project_settings", "project_filters", "object_candidates", "object_fields", "connection_used",
                "working_connections"):
        if facts.get(key) not in (None, "", []):
            label = {"action": "action_tried", "actions": "connector_actions", "input_fields": "action_input_fields",
                     "outputs": "action_outputs"}.get(key, key)
            lines.append("{}: {}".format(label, json.dumps(facts[key], ensure_ascii=False, separators=(",", ":"))))
    block = "<forge_job>\n" + "\n".join(lines) + "\n</forge_job>"
    if re.search(r"<forge_job>.*?</forge_job>", base_task, re.S):
        return re.sub(r"<forge_job>.*?</forge_job>", lambda _m: block, base_task, count=1, flags=re.S)
    return base_task + "\n\n" + block


def python_gave_up(state, index, reason):
    """Remember, briefly, why Python handed skill `index` to Integra: if Integra cannot build it either, the
    person is told both reasons."""
    why = dict(state.get("py_why") or {})
    if len(why) < 12:
        why[str(index)] = " ".join(str(reason).split())[:110]
        state["py_why"] = why


def unique_name(name, taken, limit=0):
    """`name`, or `name 2`, `name 3` ... the first that is not in `taken` (case ignored). `limit` cuts the
    name itself so that name + number still fits (Workato genie names are 35 characters at most)."""
    low = {str(t).strip().lower() for t in taken}
    if str(name).strip().lower() not in low:
        return name
    for number in range(2, 200):
        suffix = " {}".format(number)
        base = name[:limit - len(suffix)].rstrip() if limit else name
        if (base + suffix).lower() not in low:
            return base + suffix
    return name[:max(1, limit - 4)] + " " + str(len(low))


def folder_recipes(token, folder_id):
    """([{id, name, running}], error) for the recipes in a folder."""
    found, headers = [], _workato_headers(token)
    for page in range(1, PROJECT_PAGES + 1):
        body, error = _request(FOLDER_RECIPES_URL.format(folder_id, page), headers)
        if error:
            return found, error
        batch = _items(body, "items", "result", "data")
        found += [{"id": r.get("id"), "name": str(r.get("name") or "").strip(), "running": bool(r.get("running"))} for r in batch]
        if len(batch) < 100:
            break
    return found, None


def folder_recipe_names(token, folder_id):
    """({lower-case names of the recipes in a folder}, error)."""
    recipes, error = folder_recipes(token, folder_id)
    return {r["name"].lower() for r in recipes}, error


def attached_skill_recipes(token):
    """({recipe id: how many genies its skill is on}, error). Fails closed: a skill row that says nothing about its
    genies counts as on one; ids are merged with max(); pages are read until a short one, and a list too long to read
    to the end is an error (the caller then renames nothing)."""
    found, headers = {}, _workato_headers(token)
    for page in range(1, 21):
        body, error = _request(WORKATO_API + "/agentic/skills?per_page=50&page={}".format(page), headers)
        if error:
            return found, error
        batch = _items(body, "data")
        for skill in batch:
            try:
                recipe_id = int(skill.get("provider_id"))
            except (TypeError, ValueError):
                continue
            if "genies_count" not in skill and "genies" not in skill:
                count = 1
            else:
                count = max(int(skill.get("genies_count") or 0), len(skill.get("genies") or []))
            found[recipe_id] = max(found.get(recipe_id, 0), count)
        if len(batch) < 50:
            return found, None
    return found, "more skills than can be read to the end"


def rename_asset(token, kind, asset_id, new_name):
    """Rename a recipe (kind 'recipe', numeric id) or a genie (kind 'genie', its gin- handle) through the MCP.
    Returns "" or the reason it could not."""
    try:
        McpClient(token, "rename-{}".format(asset_id), timeout=20).call(
            "recipe_builder_update_asset_metadata", asset_type=kind, asset_id=asset_id, name=new_name)
    except SkillFailed as exc:
        return _text(str(exc), 160)
    return ""


def old_name(name, taken, limit=0):
    """`name (old)`, or `name (old 2)` ... the first not in `taken`; `limit` cuts the name to leave room."""
    low = {str(t).strip().lower() for t in taken}
    for number in range(1, 200):
        tag = " (old)" if number == 1 else " (old {})".format(number)
        base = name[:limit - len(tag)].rstrip() if limit else name
        if (base + tag).lower() not in low:
            return base + tag
    return name + " (old)"


def add_renamed(state, kind, old, new):
    """Keep, shortly, what was renamed: a few entries, names cut, the rest only counted (the table column is small)."""
    entries = list(state.get("renamed") or [])
    if len(entries) >= 6:
        state["renamed_more"] = int(state.get("renamed_more") or 0) + 1
    else:
        entries.append({"kind": kind, "from": _text(old, 40), "to": _text(new, 40)})
        state["renamed"] = entries


def renamed_note(state):
    """What the person is told about names: a number added to a new skill or genie, an old one renamed, a check that
    could not be made. Never more than about 900 characters (Slack's limit is 3,000)."""
    entries = state.get("renamed") or []
    lines = []
    new = [e for e in entries if e.get("kind") in ("skill", "genie")]
    old = [e for e in entries if e.get("kind") in ("old_skill", "old_genie")]
    if new:
        lines.append(":information_source: A skill or genie with the same name already existed, so a number was added to the new "
                     "one: {}. Remove the number in Workato once you have dealt with the old one.".format(
                         ", ".join("*{}* \u2192 *{}*".format(e["from"], e["to"]) for e in new)))
    if old:
        lines.append(":information_source: {} {}. Delete {} when you do not need {}.".format(
            "I renamed an old one that was not in use:" if new else
            "The old one was not in use, so I renamed it and the new one keeps the clean name:",
            ", ".join("*{}* \u2192 *{}*".format(e["from"], e["to"]) for e in old),
            "it" if len(old) == 1 else "them", "it" if len(old) == 1 else "them"))
    if lines and state.get("renamed_more"):
        lines[-1] += " (and {} more)".format(state["renamed_more"])
    if state.get("names_unchecked"):
        lines.append(":warning: I could not check whether a skill or genie with the same name already existed, so none was renamed.")
    return _text("\n" + "\n".join(lines), 900) if lines else ""


def unique_names_mode(ctx):
    """`unique_names` = off | on | old, blank = off: on = a clashing new skill or genie gets a number; old = an old one
    that is not in use is renamed instead (the new one keeps the clean name), else a number as in `on`."""
    value = str(ctx.input.get("unique_names") or "").strip().lower()
    return value if value in ("on", "old") else "off"


def ensure_unique_skill_name(ctx, row, state):
    """Once per skill, before it is built the first time: if a recipe of that name is already in the folder (an earlier
    run, or someone else's), either the old one is renamed `... (old)` (`unique_names=old`, only when it is clearly not in
    use) or this skill gets a number (`Get quote 2`). Both builders then use the name; a retry meets its own recipe.
    When anything is unclear the old recipe is left alone. Never runs once the build of the skill has started."""
    token = getattr(ctx, "workato_token", "")
    if state.get("job") != JOB_SKILL or not token or getattr(ctx, "dry_run", False):
        return
    index = state.get("next", 0)
    if index in (state.get("names_checked") or []):
        return
    spec = ctx.part("s{}".format(index)).get("spec") or {}
    if not spec.get("name") or not str(state.get("folder_id") or "").isdigit():
        return
    state["names_checked"] = list(state.get("names_checked") or []) + [index]
    if index in (state.get("py_tried") or []) or (state.get("py_ckpt") or {}).get("index") == index or state.get("retry_count"):
        ctx.save(row, {"forge_state": state})            # its recipe may already be in the folder: never mistake it for an old one
        return
    recipes, error = folder_recipes(token, state["folder_id"])
    if error:
        recipes, error = folder_recipes(token, state["folder_id"])       # once more, now: the build starts right after this
    if error:
        state["names_unchecked"] = True
        ctx.warnings.append("could not check the folder for an existing skill of that name: " + _text(error, 120))
        ctx.save(row, {"forge_state": state})
        return
    prefix = "{} · ".format(row.get("genie_name") or "")
    full = prefix + spec["name"]
    ours = {int(e["recipe_id"]) for e in state.get("plan") or [] if str(e.get("recipe_id") or "").isdigit()}
    ours |= {int(i) for i in [(state.get("py_ckpt") or {}).get("recipe_id")] if str(i or "").isdigit()}
    clash = [r for r in recipes if r["name"].lower() == full.lower()]
    clash = [r for r in clash if r["id"] not in ours]
    siblings = {str(e.get("name") or "").strip().lower() for i, e in enumerate(state.get("plan") or []) if i != index}
    if clash and unique_names_mode(ctx) == "old" and spec["name"].strip().lower() not in siblings:
        attached, problem = attached_skill_recipes(token)
        free = not problem and all(not r["running"] and attached.get(r["id"], 0) == 0 for r in clash)
        if problem:
            ctx.warnings.append("could not tell whether the old skill is in use, so it is left alone: " + _text(problem, 100))
        taken = {r["name"].lower() for r in recipes}
        done = []
        for r in clash if free else []:
            new_old = old_name(r["name"], taken)
            why = rename_asset(token, "recipe", r["id"], new_old)
            if why:
                ctx.warnings.append("could not rename the old '{}': {}".format(_text(r["name"], 60), why))
                break
            taken.add(new_old.lower())
            done.append((r["name"], new_old))
        for was, now in done:
            add_renamed(state, "old_skill", was[len(prefix):] if was.startswith(prefix) else was,
                        now[len(prefix):] if now.startswith(prefix) else now)
        if free and len(done) == len(clash):
            ctx.save(row, {"forge_state": state})
            return
    taken = {r["name"][len(prefix):].lower() for r in recipes if r["name"].lower().startswith(prefix.lower())} | siblings
    new = unique_name(spec["name"], taken) if clash or spec["name"].strip().lower() in taken else spec["name"]
    if new != spec["name"]:
        ctx.save_part("s{}".format(index), {"status": "planned", "genie_name": new}, {"spec": bound(dict(spec, name=new))})
        state["plan"][index]["name"] = new
        add_renamed(state, "skill", spec["name"], new)
    ctx.save(row, {"forge_state": state})


GENIE_IDLE_STATES = ("stopped", "inactive")


def ensure_unique_genie_name(ctx, row, state):
    """Once, before the genie is created: if a genie of that name exists that this setup did not make, the old one is
    renamed `... (old)` when `unique_names=old` and it is clearly idle (state stopped or inactive, instructions read and
    not ours), else this one gets a number (`snap support 2`), instead of failing with 'Name has already been taken'."""
    token = getattr(ctx, "workato_token", "")
    if state.get("job") != JOB_GENIE or state.get("add_to") or state.get("genie_name_checked") or not token \
            or getattr(ctx, "dry_run", False):
        return
    state["genie_name_checked"] = True
    headers = _workato_headers(token)
    genies, error = list_genies(headers)
    if error:
        genies, error = list_genies(headers)
    if error:
        state["names_unchecked"] = True
        ctx.warnings.append("could not check for a genie of that name: " + _text(error, 120))
        ctx.save(row, {"forge_state": state})
        return
    name = genie_short_name(state.get("genie_name") or row.get("genie_name"))
    marker = genie_build_marker(ctx.key)
    genie, conflict = find_genie(genies, name, marker, state.get("resume_genie_id") or "")
    if genie or not conflict:
        ctx.save(row, {"forge_state": state})
        return
    # the list may omit instructions: read EVERY genie of that name before calling any of them someone else's
    same = [g for g in genies if str(g.get("name") or "").strip().lower() == name.strip().lower()]
    strangers, unreadable = [], False
    for g in same:
        body, problem = _request(GENIE_API_URL.format(g.get("id")), headers)
        text = str(((body or {}).get("data") or {}).get("instructions") or "") if not problem else None
        if text is None:
            unreadable = True
            strangers.append(g)
        elif marker in text:
            ctx.save(row, {"forge_state": state})            # this setup's own genie: a retry reuses it, nothing to rename
            return
        else:
            strangers.append(g)
    if unreadable:
        ctx.warnings.append("could not read a genie of that name, so it is left alone")
    if unique_names_mode(ctx) == "old" and not unreadable and all(str(g.get("state") or "") in GENIE_IDLE_STATES for g in strangers):
        taken = [g.get("name") for g in genies]
        moved = []
        for g in strangers:
            new_old = old_name(str(g.get("name") or ""), taken, GENIE_NAME_MAX)
            why = rename_asset(token, "genie", g.get("id"), new_old)
            if why:
                ctx.warnings.append("could not rename the old genie '{}': {}".format(_text(g.get("name"), 40), why))
                break
            taken.append(new_old)
            moved.append((g.get("name"), new_old))
        for was, now in moved:
            add_renamed(state, "old_genie", was, now)
        if len(moved) == len(strangers):
            ctx.save(row, {"forge_state": state})
            return
    new = unique_name(name, [g.get("name") for g in genies], GENIE_NAME_MAX)
    state["genie_name"] = new
    add_renamed(state, "genie", name, new)
    ctx.save(row, {"forge_state": state})


def python_job_done(ctx, row, state):
    """forge_next, the top of the recipe's loop. When this job is one Python does (a skill with
    `skill_builder` = python, the genie with `genie_creator` = python), do it here, keep what came
    out in the outline (py_pending) and give Integra nothing to do: forge_result, called right after,
    records that instead of Integra's answer. Returns True when the job was done here, False when it
    is Integra's (nothing is done and nothing is stored: the loop goes on exactly as before).

    The recipe loop calls 'Assign task to genie' after forge_next whatever it returned. With a Python job
    the task is EMPTY: the console recipe should skip that step when forge_task_instructions is blank.
    Until it does, Integra is sent an empty task and whatever it answers (or its error) is ignored."""
    token = getattr(ctx, "workato_token", "")
    job = state.get("job")
    if not token or getattr(ctx, "dry_run", False) or state.get("choosing") or state.get("connecting"):
        return False
    index = state.get("next", 0) if job == JOB_SKILL else None
    pending = state.get(PY_PENDING)
    if pending and pending.get("job") == job and pending.get("index") == index:
        # forge_next again (a replayed step, or Try again after forge_result never came): the job was
        # already done here and its outcome is still waiting. Say so again; never do it twice.
        ctx.result.update({"call_forge": True, "forge_job": job, "forge_message_ts": state.get("card_ts", ""),
                           "genie_folder_id": str(state.get("folder_id") or ""), "forge_task_instructions": ""})
        return True
    if job == JOB_SKILL and state.get("fixing"):
        return False                                     # Integra is repairing this skill's plan entry
    if job == JOB_SKILL and skill_builder_mode(ctx.input.get("skill_builder")) == "python":
        tried = list(state.get("py_tried") or [])
        ckpt = state.get("py_ckpt") if (state.get("py_ckpt") or {}).get("index") == index else None
        if ckpt and ckpt.get("running"):
            # the call that was building it never came back (a timeout): part of a stage is in the recipe, so
            # Python must not carry on from the old checkpoint. Integra takes over, as for any other failure.
            state.pop("py_ckpt", None)
            python_gave_up(state, index, "its earlier call did not finish")
            ctx.save(row, {"forge_state": state})
            ctx.warnings.append("Python's earlier call for skill {} did not finish, Integra will build it".format(index + 1))
            return False
        spec = ctx.part("s{}".format(index)).get("spec") if (index not in tried or ckpt) else None
        if not spec:
            return False
        spec = with_project_action(ctx, row, state, spec)
        returns_mode = skill_returns_mode(ctx.input.get("skill_returns"))
        if returns_mode == "fields":
            spec = with_project_fields(ctx, row, state, spec)
        if not ckpt:
            state["py_tried"] = tried + [index]         # a crash or a timeout never repeats the attempt
        state["py_ckpt"] = dict(ckpt or {"index": index}, running=True)
        ctx.save(row, {"forge_state": state})
        started = time.time()
        facts = {}
        connections = dict(state.get("connections") or {})
        connector_key = str(spec.get("connector") or spec.get("connection_provider") or "").strip()
        if spec.get("connection_id") and connector_key:      # the AI repair picked another working connection
            connections[connector_key] = {"id": str(spec["connection_id"]), "name": ""}
        mcp = McpClient(token, "forge-{}-s{}".format(re.sub(r"[^A-Za-z0-9]+", "-", ctx.key), index), timeout=20)
        mcp.deadline = started + SKILL_TIME_BUDGET + 10     # the Workato Python step is cut at 90 seconds
        try:
            out = build_skill(mcp, spec, row.get("genie_name") or "", state.get("folder_id"),
                              connections, budget=SKILL_TIME_BUDGET, yield_after=SKILL_YIELD_AFTER,
                              shape=skill_shape_mode(ctx.input.get("skill_shape")),
                              verify=(skill_tester(ctx, row, state, spec, deadline=mcp.deadline)
                                      if skill_test_mode(ctx.input.get("skill_test")) == "on" else None),
                              returns_mode="record" if returns_mode == "record" else "fields", facts=facts,
                              lookup_style=skill_lookup_mode(ctx.input.get("skill_lookup")),
                              checkpoint={k: v for k, v in (ckpt or {}).items() if k not in ("index", "running")})
        except (SkillUnsupported, SkillFailed) as exc:
            state.pop("py_ckpt", None)
            python_gave_up(state, index, str(exc))
            if start_repair(ctx, row, state, index, spec, str(exc), facts, mcp):
                ctx.save(row, {"forge_state": state})
                ctx.warnings.append("Python could not build '{}': {}. Integra is asked to correct the plan (round {})".format(
                    spec.get("name"), _text(str(exc), 160), state["fixing"]["round"]))
                return False
            ctx.save(row, {"forge_state": state})
            ctx.warnings.append("Python did not build '{}', Integra will: {}".format(spec.get("name"), _text(str(exc), 200)))
            return False
        except Exception as exc:                                                  # noqa: BLE001
            state.pop("py_ckpt", None)
            python_gave_up(state, index, "{}: {}".format(type(exc).__name__, exc))
            ctx.save(row, {"forge_state": state})
            ctx.warnings.append("Python skill build stopped, Integra will build '{}': {}: {}".format(
                spec.get("name"), type(exc).__name__, _text(str(exc), 160)))
            return False
        if out.get("continue"):
            # not finished: a few stages are done and kept in the MCP session. Keep where it got to, and let
            # the loop come back (forge_result records nothing, forge_next carries on from the next stage).
            state["py_ckpt"] = dict(out["checkpoint"], index=index)
            state[PY_PENDING] = {"job": job, "index": index, "continue": True, "fields": {}}
            ctx.save(row, {"forge_state": state})
            ctx.result.update({"call_forge": True, "forge_job": job, "forge_message_ts": state.get("card_ts", ""),
                               "genie_folder_id": str(state.get("folder_id") or ""), "forge_task_instructions": ""})
            return True
        state.pop("py_ckpt", None)
        tested = out.get("tested") or {}
        if tested and tested.get("ok") is False and start_repair(
                ctx, row, state, index, spec, "the skill was built (recipe {}) but its test run went wrong: {}".format(
                    out.get("recipe_id"), tested.get("text")), facts, mcp):
            # a skill whose test run errs is not put on the genie: Integra corrects the plan, Python builds it again
            ctx.save(row, {"forge_state": state})
            ctx.warnings.append("'{}' was built but its test run went wrong (recipe {} is left aside); Integra is asked "
                                "to correct the plan (round {})".format(spec.get("name"), out.get("recipe_id"),
                                                                        state["fixing"]["round"]))
            return False
        fields = {"forge_status": "success", "forge_error": "", "forge_genie_id": "", "forge_plan_json": "",
                  "forge_project_knowledge": "",
                  "forge_summary": "{} (Python)".format(out["summary"]),
                  "forge_skills_json": json.dumps([dict({
                      "handle": out["handle"], "name": spec.get("name"), "recipe_id": out["recipe_id"],
                      "save_status": out["save_status"]},            # the description is in the plan row already
                      **({"tested": out["tested"]} if out.get("tested") else {}))])}
    elif job == JOB_GENIE and genie_creator_mode(ctx.input.get("genie_creator")) == "python":
        shared = []
        handle = str(ctx.input.get("analyst_skill_handle") or "").strip()
        no_skills = skill_mode(state) == SKILLS_NONE and not state.get("add_to")
        if handle.startswith("skl-") and (not no_skills or analyst_skill_always_mode(
                ctx.input.get("analyst_skill_always")) == "on"):
            shared.append({"handle": handle, "name": ANALYST_SKILL_NAME})
        try:
            done = create_genie_python(token, row, ctx.key, state, ctx.attach_list(state),
                                       ctx.part("notes").get("text", ""), shared, add_to=bool(state.get("add_to")),
                                       number_on_clash=python_names_on(ctx))
        except Exception as exc:                                                  # noqa: BLE001
            # No hand-off to Integra here: a clean failure the card can show and retry.
            done = {"genie_id": "", "summary": "", "error": "Python could not create the genie: {}: {}".format(
                type(exc).__name__, _text(str(exc), 200))}
        if done.get("renamed"):
            state["genie_name"] = done["renamed"][1]
            add_renamed(state, "genie", done["renamed"][0], done["renamed"][1])
        if done["genie_id"] and not state.get("add_to"):
            state["resume_genie_id"] = done["genie_id"]      # a retry updates this one, and the check agrees
        fields = {"forge_status": "failed" if done["error"] else "success", "forge_error": done["error"],
                  "forge_genie_id": done["genie_id"], "forge_summary": done["summary"],
                  "forge_skills_json": "", "forge_plan_json": "", "forge_project_knowledge": ""}
    else:
        return False
    state[PY_PENDING] = {"job": job, "index": index, "fields": fields}
    ctx.save(row, {"forge_state": state})
    ctx.result.update({"call_forge": True, "forge_job": job, "forge_message_ts": state.get("card_ts", ""),
                       "genie_folder_id": str(state.get("folder_id") or ""), "forge_task_instructions": ""})
    return True


def python_names_on(ctx):
    """The names rule is on for `unique_names` = on or old; blank (the default) = off, nothing changes."""
    return unique_names_mode(ctx) != "off"


def handle_integra_next(ctx):
    """Top of the recipe's REPEAT loop: hand back the task for Integra's next job,
    read from the saved progress. Posts and changes nothing, so every step in the
    loop only uses outputs from steps above it in the same round."""
    row = ctx.load(ctx.click["key"])
    state = integra_state(row)
    if (state.get("job") not in (JOB_PLAN, JOB_SKILL, JOB_GENIE) or row.get("status") != STATUS_BUILDING
            or state.get("choosing") or state.get("connecting")):
        ctx.warnings.append("nothing for Integra to do (status {}, job {})".format(
            row.get("status"), state.get("job")))
        return "build"
    if python_names_on(ctx):
        ensure_unique_skill_name(ctx, row, state)
        ensure_unique_genie_name(ctx, row, state)
    if python_job_done(ctx, row, state):
        return "build"
    ctx.next_integra_job(row, state, state.get("card_ts", ""))
    return "build"


def handle_integra_result(ctx):
    """One Integra job has finished. Called by the function recipe, not a button,
    with message_ts = the building card. Records the result, updates the card,
    and hands the recipe the next job (call_forge) until the genie exists.

    Integra's plan, each skill's result and the project notes go in part rows; the
    setup row keeps only the outline. A refused table write ends the loop with
    Try again, from what was saved before, instead of leaving the card hanging."""
    row = ctx.load(ctx.click["key"])
    state = deepcopy(integra_state(row))
    job = state.get("job") or JOB_PLAN
    if (row.get("status") != STATUS_BUILDING or job == JOB_DONE
            or state.get("choosing") or state.get("connecting")):
        ctx.warnings.append("ignored an Integra result for a build that is no longer waiting for it")
        return "build"
    state["job"] = job
    pending = state.pop(PY_PENDING, None)
    mine = bool(pending and pending.get("job") == job and pending.get("index") == (
        state.get("next", 0) if job == JOB_SKILL else None))
    if mine and not pending.get("continue"):
        ctx.input = dict(ctx.input, **pending["fields"])     # done in Python: Integra's answer is not read
    # Callbacks can carry the original click's timestamp. Use the current building card.
    ctx.click["message_ts"] = state.get("card_ts") or ctx.click["message_ts"]
    ctx.click["channel"] = state.get("card_channel") or ctx.click["channel"]
    root = str(row.get("setup_thread_ts") or "")
    ctx.click["thread_ts"] = state.get("card_thread_ts") or (
        root if re.fullmatch(r"\d+\.\d+", root) else ctx.click.get("thread_ts", ""))
    error = str(ctx.input.get("forge_error") or "").strip()
    summary = " ".join(str(ctx.input.get("forge_summary") or "").split())
    status = str(ctx.input.get("forge_status") or "").strip().lower()
    genie_id = str(ctx.input.get("forge_genie_id") or "").strip()
    ctx.result["forge_job"] = job
    detail = fail_detail_mode(ctx.input.get("fail_detail")) == "on"

    answered = any(str(ctx.input.get(name) or "").strip() for name in (
        "forge_status", "forge_error", "forge_genie_id", "forge_skills_json", "forge_plan_json", "forge_summary"))
    if not answered:
        error = "Assign task to Integra returned no result or error. Check the Workato job log for the timeout or failure."
    elif status == "failed" and not error:
        error = summary or "Integra reported a failure without returning an error message."

    renamed_text = ""
    try:
        if mine and pending.get("continue"):
            # Python's build of this skill is part way (see python_job_done): nothing to record yet. Keep the
            # checkpoint and let the loop come round again; forge_next then carries on from the next stage.
            ctx.save(row, {"forge_state": state})
            ctx.next_integra_job(row, state, ctx.click["message_ts"])
            ctx.result["forge_job"] = job
            return "build"
        if job == JOB_PLAN:
            raw_plan = ctx.input.get("forge_plan_json")
            systems_on = plan_systems_mode(ctx.input.get("plan_systems")) == "on" and not state.get("data_tables_only")
            plan = _integra_plan(raw_plan, MAX_SKILLS * 3 if systems_on else MAX_SKILLS)
            knowledge = ctx.input.get("forge_project_knowledge")
            blank = (not str(raw_plan or "").strip() and not summary and not str(knowledge or "").strip())
            bad = ""
            if error or plan_unreadable(raw_plan):
                bad = error or ("Integra returned an unreadable plan. " + summary).strip()
            elif not plan and blank:
                # 2026-12-08 live: Integra said success with every field empty. That is no answer (an "Add skills"
                # run used to read it as "nothing missing")
                bad = "Integra sent an empty answer (no plan, no summary)."
            elif not plan and not state.get("add_to"):
                bad = ("Integra returned no skills in the plan. " + summary).strip()
            if bad and int(state.get("retry_count") or 0) + 1 >= PLAN_FALLBACK_AFTER and not state.get("data_tables_only"):
                fallback, fallback_notes = python_plan(ctx, row, state)
                if fallback or state.get("add_to"):
                    ctx.warnings.append("plan made by the console from the project's recipes: " + _text(bad, 200))
                    plan, knowledge, summary, bad = fallback, fallback_notes, "Planned by the console from the recipes.", ""
                    state["plan_by"] = "console"
                    if not plan:                     # add skills: the genie already has one for every record
                        summary = ""
            if bad:
                return ctx.retry_integra(row, state, bad + " Asking again.")
            plan_notes = []
            if systems_on:
                plan, plan_notes = complete_plan(ctx, row, state, plan)
                if plan_notes:
                    ctx.warnings.append("plan: " + "; ".join(plan_notes))
                    state["plan_notes"] = _text("; ".join(plan_notes), 300)
            if state.get("add_to") and not plan:
                clear_integra_retry(state)
                state["job"] = JOB_DONE
                ctx.save(row, {"status": STATUS_ADD_DONE, "forge_state": state})
                ctx.done(":information_source: Integra found no skill that this genie doesn't "
                         "already have." + (" It said: " + _text(summary, 300) if detail and summary else ""))
                clean_up_setup(ctx, ctx.key, row)
                return "build"
            clear_integra_retry(state)
            notes, asked = split_ask_lines(knowledge)
            notes = cap_lines(notes, NOTES_MAX)
            ctx.save_part("notes", {"status": "notes"}, dict({"text": notes}, **({"ask": asked} if asked else {})))
            for index, spec in enumerate(plan):
                ctx.save_part("s{}".format(index),
                              {"status": "planned", "genie_name": spec["name"]},
                              {"spec": bound(spec)})
            state.update({"plan": [{"name": spec["name"],
                                    "about": _text(spec.get("description") or "", 75),
                                    "app": plan_app(spec)}
                                   for spec in plan],
                          "next": 0, "job": JOB_SKILL})
            conn_mode = connections_mode(ctx.input.get("connections"))
            picking = bool(state.get("add_to") or skill_mode(state) == SKILLS_PICK)
            if not state.get("data_tables_only") and conn_mode != "off":
                state["conn_mode"] = conn_mode
            if not state.get("data_tables_only") and conn_mode in ("auto", "quiet") and picking:
                # auto: the connections are worked out once the person has picked the skills, and only
                # for the apps those skills read (handle_skills_pick)
                state["conn_after_pick"] = True
            elif not state.get("data_tables_only") and conn_mode != "off":
                # A data_tables_only plan is only workato_db_table skills, which need no
                # connection (see integra.md): skip resolving the project's own, so "No skills"
                # with data_table_skills on never pauses for a connections pick.
                # ask: every app the project uses, as before; auto: only the apps the planned skills read.
                ask = ctx.resolve_connections(row, state, conn_mode,
                                              None if conn_mode == "ask" else plan_apps(state["plan"]))
                if ask:
                    # The recipes use several connections for one app: ask once, before anything is
                    # built. Nothing more is handed to the loop until the answer comes back as a click.
                    state["connecting"] = True
                    ctx.save(row, {"forge_state": state})
                    ctx.done(":white_check_mark: Integra planned {} skill{}".format(
                        len(plan), "" if len(plan) == 1 else "s") + plan_notes_line(plan_notes))
                    ctx.post("Which connections?", connections_blocks(ctx.key, ask))
                    return "build"
            if not state.get("data_tables_only") and (state.get("add_to") or skill_mode(state) == SKILLS_PICK):
                # Stop here and let the person choose: nothing more is handed to the recipe's
                # loop (call_forge stays false) until the pick comes back as a click.
                state["choosing"] = True
                ctx.save(row, {"forge_state": state})
                ctx.done(":white_check_mark: Integra found {} skill{} {}".format(
                    len(plan), "" if len(plan) == 1 else "s",
                    "this genie doesn't have yet" if state.get("add_to") else "to choose from") + plan_notes_line(plan_notes))
                ctx.post("Pick the skills to build", skills_pick_blocks(
                    ctx.key, plan_entries(state), "Which skills should Integra build?",
                    ACTION_SKILLS_PICK, "Build selected skills", cancel=True,
                    skip=not state.get("add_to")))
                return "build"

        elif job == JOB_SKILL and state.get("fixing"):
            # Integra's answer to a fix_skill job: a corrected plan entry for Python to build again
            index = state.get("next", 0)
            fixing = state["fixing"]
            spec = ctx.part("s{}".format(index)).get("spec") or {}
            fixed = fixed_spec(spec, ctx.input.get("forge_plan_json")) if not error else None
            ask_again = fixed is None and int(fixing.get("tries") or 0) + 1 < FIX_TRIES and status != "failed"
            if fixed is None and (error or summary):
                fix_part = ctx.part("f{}".format(index)) or {}
                fix_part["history"] = list(fix_part.get("history") or []) + [
                    {"round": fixing.get("round", 1), "by": "integra", "error": _text(error or summary, 400)}]
                try:
                    ctx.save_part("f{}".format(index), {"status": "fixing"}, fit_facts(fix_part))
                except Exception:                                                 # noqa: BLE001
                    pass
            if ask_again:
                fixing["tries"] = int(fixing.get("tries") or 0) + 1        # an empty or unusable answer: ask again
            elif fixed is None:
                state.pop("fixing", None)                   # this round is over; Python's hand-over goes on as before
                why = dict(state.get("py_why") or {})
                if error or summary:
                    why[str(index)] = _text("{} (AI repair: {})".format(why.get(str(index), ""), error or summary), 220)
                    state["py_why"] = why
            else:
                ctx.save_part("s{}".format(index), {"status": "planned"}, {"spec": bound(fixed)})
                state.pop("fixing", None)
                state["py_tried"] = [i for i in state.get("py_tried") or [] if i != index]
                state["plan"][index]["fixed"] = fixing.get("round", 1)
            clear_integra_retry(state)

        elif job == JOB_SKILL:
            index = state.get("next", 0)
            entry = state["plan"][index]
            spec = ctx.part("s{}".format(index)).get("spec") or {}
            built = _integra_skills(ctx.input.get("forge_skills_json"))
            skill = built[0] if built else None
            if skill:
                skill["handle"] = skill.get("handle") or skill.get("skill_handle")
                skill.setdefault("description", spec.get("description", ""))
            if error:
                failure = error
            elif not skill:
                failure = no_skill_reason(ctx.input)
            elif draft_skills([skill]):
                failure = ("The skill was saved only as a draft. " + summary).strip()
            else:
                failure = ""
            kind, allowed, hint = classify_failure(failure, ctx.input.get("integra_retry"))
            tries = state.get("retry_count", 0)
            if failure and tries < allowed:
                return ctx.retry_integra(row, state, failure)
            clear_integra_retry(state)
            if failure and kind == "tools_missing" and skill_builder_mode(ctx.input.get("skill_builder")) != "python":
                # Every skill still to build would fail the same way: stop here, Try again resumes it.
                return ctx.integra_failed(row, state, failure_text(failure, tries, hint))
            if failure:
                reason = "After {} automatic retr{}: {}".format(tries, "y" if tries == 1 else "ies", failure) if tries else failure
                room = 70 if kind == "tools_missing" else 120
                if (state.get("py_why") or {}).get(str(index)) and kind == "tools_missing":
                    # Python's reason is the real one: Integra only failed because it had no tools
                    reason = "Python could not build it: {}. Integra could not take over (its builder tools were " \
                             "missing).".format(_text(state["py_why"][str(index)], 200))
                elif (state.get("py_why") or {}).get(str(index)):
                    reason = "Integra: {} (Python tried first and said: {})".format(
                        _text(reason, room), _text(state["py_why"][str(index)], 90))
                elif kind == "tools_missing":
                    reason = _text(reason, 200)
                if kind == "tools_missing" and not (state.get("py_why") or {}).get(str(index)):
                    reason += " Check the Integra genie's tool settings."
                reason = _text(reason, FAIL_DETAIL_CHARS)
                entry.update({"state": "failed", "reason": reason})
                outcome, status = {"spec": spec, "error": reason}, "failed"
            else:
                entry.update({"state": "built", **{key: skill[key] for key in (
                    "handle", "recipe_id", "save_status", "tested") if skill.get(key) not in (None, "")}})
                outcome, status = {"spec": spec, "result": bound(skill)}, "built"
            ctx.save_part("s{}".format(index), {"status": status}, outcome)
            forget_skill(state, index)
            state["next"] = index + 1
            while state["next"] < len(state["plan"]) and \
                    state["plan"][state["next"]].get("state") == "skipped":
                state["next"] += 1                  # a skill the person left out
            if state["next"] >= len(state["plan"]):
                state["job"] = JOB_GENIE

        else:                                        # create_genie
            resume_id = state.get("resume_genie_id")
            if resume_id and genie_id.startswith("gin-") and genie_id != resume_id:
                error = error or "Integra returned a different genie ID while resuming {}.".format(resume_id)
            if error or not genie_id.startswith("gin-"):
                if genie_id.startswith("gin-") and not state.get("add_to"):
                    state.setdefault("resume_genie_id", genie_id)
                reason = ("Integra did not return a genie ID (gin-...). " + summary).strip()
                return ctx.retry_integra(row, state, error or reason)
            clear_integra_retry(state)
            state["job"] = JOB_DONE
            skills = built_skills(state)
            if state.get("add_to"):
                finish_add(ctx, row, state, skills)
                return "build"
            renamed_text = renamed_note(state)
            forget_build(state)
            ctx.save(row, {"id": genie_id, "skills": skills, "status": STATUS_BUILT,
                           "forge_state": state})
            ctx.result.update({"genie_handle": genie_id, "skills_count": len(skills)})

        if job != JOB_GENIE:
            ctx.save(row, {"forge_state": state})
    except StepError as exc:
        saved = deepcopy(integra_state(row))
        saved.pop(PY_PENDING, None)
        if row.get("status") != STATUS_BUILDING or (saved.get("job") or JOB_PLAN) != job:
            raise
        saved["job"] = job
        if job == JOB_GENIE and not saved.get("add_to") and genie_id.startswith("gin-"):
            saved.setdefault("resume_genie_id", genie_id)
        return ctx.retry_integra(row, saved, str(exc))

    if job == JOB_GENIE:
        # The notification text carries the mention too: it is what the push shows.
        failed = [s for s in state["plan"] if s.get("state") == "failed"]
        text = "{}{} is ready to switch on".format(_mention(row), row.get("genie_name"))
        if failed:
            text += ", but {} skill{} could not be built".format(
                len(failed), "" if len(failed) == 1 else "s")
        post_confirm(ctx, text, row)
        ctx.done(":hammer_and_wrench: Integra built *<{}|{}>* with {} skill{}.{}".format(
            GENIE_URL.format(genie_id), row.get("genie_name"), ctx.result["skills_count"],
            "" if ctx.result["skills_count"] == 1 else "s",
            (not_built_note(failed, detail) if failed else "") + renamed_text))
        return "confirm"

    # More to do: show where we are, and hand over the next job.
    ctx.slack.update(ctx.click["channel"], ctx.click["message_ts"],
                     "Integra is building {}".format(row.get("genie_name")),
                     building_blocks(row, state, detail=detail))
    ctx.next_integra_job(row, state, ctx.click["message_ts"])
    return "build"


CONFIRM_LOOKS = (("new", confirm_message_sections), ("single", confirm_message_table),
                 ("old", confirm_message))


def post_confirm(ctx, text, row):
    """Post the confirm summary in the look asked for (the look input: new = a table per kind,
    single = one table, old = text lists; blank = new). When Slack refuses a look
    (invalid_blocks), the next plainer one is posted and the reason goes in warnings."""
    wanted = str(ctx.input.get("look") or "").strip().lower()
    names = [name for name, _ in CONFIRM_LOOKS]
    for name, build in CONFIRM_LOOKS[names.index(wanted) if wanted in names else 0:]:
        try:
            ctx.post(text, *build(ctx.key, row))
            return
        except StepError as exc:
            if name == "old":
                raise
            ctx.warnings.append("confirm look '{}' was refused, trying a plainer one: {}".format(name, exc))
            ctx.slack.errors = []


def hello_question_fields(ctx, row):
    """{"workato_projects": ...} with the questions Integra wrote for the hello message, or {} (nothing to add, the
    `hello_questions` switch is off, or anything went wrong: the responder then makes plain ones). Never raises."""
    if hello_questions_mode(getattr(ctx, "input", {}).get("hello_questions")) != "on":
        return {}
    try:
        asked = ctx.part("notes").get("ask") or {}
        projects, count = with_questions(_load_list(row.get("workato_projects")), asked)
        return {"workato_projects": projects} if count else {}
    except Exception as exc:                                                  # noqa: BLE001
        ctx.warnings.append("hello questions: " + _text(str(exc), 160))
        return {}


def handle_confirm(ctx):
    row = ctx.load(ctx.click["key"])
    channels = setup_channels(row)
    keyword = row.get("invoke_keyword")
    if row.get("status") != STATUS_BUILT or not row.get("id") or not channels or not keyword:
        raise StepError("This genie is not ready to confirm.")
    final_key = "{}:{}".format(keyword, channels[0])
    if ctx.load(final_key, required=False):
        conflict = channels[0]
    else:
        conflict, error = channel_with_keyword(ctx.table, channels, keyword)
        if error:
            raise StepError("Could not check <#{}> for `{}`: {}".format(conflict, keyword, error))
    if conflict:
        raise StepError("`{}` was taken in <#{}> while you were setting up. Type "
                        "recipeconfig to start again with another keyword.".format(keyword, conflict))
    # Stage links first. They resolve only once the primary row is active; a failed
    # write leaves the draft confirmable and the next click reuses the saved links.
    for channel in channels[1:]:
        ensure_channel_link(ctx, row, channel)

    # Skills are recipes: a stopped one fails every call. Start them first.
    started, failed = ctx.start_recipes(_load_list(row.get("skills")))
    ctx.result["recipes_started"] = started
    # ...the knowledge base, if one was made, onto the genie before it starts...
    state = dict(integra_state(row))
    kb = state.get("kb") or {}
    kb_error = ctx.attach_kb(row.get("id"), kb) if kb.get("id") else ""
    ctx.result.update({"kb_id": kb.get("id", ""), "kb_name": kb.get("name", "")})
    # ...then the genie. Not starting it must not lose the setup: say so and carry on.
    genie_error = ctx.start_genie(row.get("id"))
    # ...and the app into each selected channel, so its messages reach the responder.
    member_errors = []
    for channel in channels:
        error = ctx.slack.join(channel)
        if error:
            member_errors.append((channel, error))
            ctx.warnings.append("Slack channel {}: {}".format(channel, error))
    persona = PERSONA_BY_KEY.get(row.get("persona")) or {}
    state.pop("additional_channels", None)
    fields = {"record_key": final_key, "status": STATUS_ACTIVE,
              "system_prompt": persona.get("instructions", ""), "forge_state": state}
    fields.update(hello_question_fields(ctx, row))
    ctx.save(row, fields)
    ctx.result["record_key"] = final_key
    clean_up_setup(ctx, ctx.click["key"])           # the genie is live: Integra's working rows are not needed
    note = ""
    if failed:
        note = ("\n:warning: Couldn't start {} skill recipe{}: {}. Start {} in Workato, or "
                "the genie can't use {}.".format(len(failed), "" if len(failed) == 1 else "s",
                                                ", ".join(failed),
                                                "it" if len(failed) == 1 else "them",
                                                "it" if len(failed) == 1 else "them"))
    if kb_error:
        note += ("\n:warning: Couldn't attach the knowledge base {}: {}. Open <{}|the "
                 "genie> and add it there.".format(kb_link(kb), kb_error,
                                                  GENIE_URL.format(row.get("id"))))
    elif kb.get("id"):
        note += "\n:books: Knowledge base {} is attached.".format(kb_link(kb))
    if member_errors:
        bot = ctx.slack.bot_user_id()
        issues = ["• <#{}> — {}".format(channel, _text(error, 120))
                  for channel, error in member_errors[:SUMMARY_LIST_MAX]]
        if len(member_errors) > SUMMARY_LIST_MAX:
            issues.append("… and {} more".format(len(member_errors) - SUMMARY_LIST_MAX))
        note += ("\n:warning: The Slack app couldn't join these channels:\n{}\n"
                 "For a private channel, use `/invite` to add {}.".format(
                     "\n".join(issues), "<@{}>".format(bot) if bot else "this app"))
    destinations = channel_mentions(channels)
    if genie_error:
        ctx.done(":warning: *{}* is set up, but its genie isn't running: {}\nOpen <{}|the genie> "
                 "and click Start (the API client's role needs the Genies Start/Stop privilege), "
                 "then type `{}` in {}.{}".format(
                     genie_link(row), genie_error, GENIE_URL.format(row.get("id")), keyword, destinations, note))
        return "active"
    ctx.done(":tada: *{}* is live. Type `{}` in {} to ask it anything about {}.{}"
             .format(genie_link(row), keyword, destinations, project_links(row.get("workato_projects")), note))
    return "active"


def handle_cancel(ctx):
    row = ctx.load(ctx.click["key"])
    ctx.save(row, {"record_key": CANCELLED_PREFIX + ctx.key[len(DRAFT_PREFIX):],
                   "status": STATUS_CANCELLED})
    ctx.done(":x: Setup cancelled. Type `recipeconfig` to start again.")
    return "cancelled"


HANDLERS = {
    "start": handle_start,
    ACTION_PERSONA: handle_persona,
    ACTION_PERSONA_PICK: handle_persona_pick,
    ACTION_PROJECTS: handle_projects,
    ACTION_PROJECTS_NEXT: handle_projects_page,
    ACTION_PROJECTS_PREV: handle_projects_page,
    ACTION_DETAILS: handle_details,
    ACTION_KB_CREATE: handle_kb_create,
    ACTION_KB_SKIP: handle_kb_skip,
    ACTION_INTEGRA_RETRY: handle_integra_retry,
    ACTION_INTEGRA_NEXT: handle_integra_next,
    ACTION_INTEGRA_RESULT: handle_integra_result,
    ACTION_KB_ATTACH_RESULT: handle_kb_attach_result,
    ACTION_CONFIRM: handle_confirm,
    ACTION_CANCEL: handle_cancel,
    ACTION_NEW: handle_new,
    ACTION_CONNECTIONS_PICK: handle_connections_pick,
    ACTION_PAUSE: handle_pause,
    ACTION_RESUME: handle_resume,
    ACTION_DELETE: handle_delete,
    ACTION_DELETE_APPLY: handle_delete_apply,
    ACTION_MANAGE: handle_choose_manage,
    ACTION_MANAGE_DONE: handle_choose_manage,
    ACTION_INSTR: handle_instr,
    ACTION_INSTR_EDIT: handle_instr_edit,
    ACTION_INSTR_SAVE: handle_instr_save,
    ACTION_INSTR_APPLY: handle_instr_apply,
    ACTION_INSTR_RESTORE: handle_instr_restore,
    ACTION_INSTR_FILE: handle_instr_file,
    ACTION_INSTR_ADD: handle_instr_add,
    ACTION_INSTR_SYNC: handle_instr_sync,
    ACTION_INSTR_ADD_SAVE: handle_instr_add_save,
    ACTION_INSTR_PLACE: handle_instr_place,
    ACTION_PROJECTS_ADD: handle_manage_projects,
    ACTION_PROJECTS_ADD_APPLY: handle_manage_projects,
    ACTION_PROJECTS_REMOVE: handle_manage_projects,
    ACTION_PROJECTS_REMOVE_APPLY: handle_manage_projects,
    ACTION_CHANNELS: handle_channels,
    ACTION_CHANNELS_SAVE: handle_channels_save,
    ACTION_RESYNC: handle_resync,
    ACTION_DESC: handle_desc,
    ACTION_DESC_SAVE: handle_desc_save,
    ACTION_DESC_APPLY: handle_desc_apply,
    ACTION_DOCS: handle_docs,
    ACTION_DOCS_SAVE: handle_docs_save,
    ACTION_KB_ADD: handle_kb_add,
    ACTION_KB_ADD_SAVE: handle_kb_add_save,
    ACTION_SKILLS_PICK: handle_skills_pick,
    ACTION_SKILLS_NONE: handle_skills_none,
    ACTION_SKILLS_ADD: handle_skills_add,
    ACTION_SKILLS_REMOVE: handle_skills_remove,
    ACTION_SKILLS_REMOVE_APPLY: handle_skills_remove_apply,
    ACTION_KB_RESYNC: handle_kb_resync,
    ACTION_KB_SYNC_LIST: handle_kb_sync_list,
}


# --------------------------------------------------------------------------
# Context: what every handler shares
# --------------------------------------------------------------------------

class StepError(Exception):
    pass


class Context(object):
    def __init__(self, input, click, result):
        dry_run = str(input.get("dry_run") or "").lower() in ("true", "1", "yes")
        self.input = input
        self.dry_run = dry_run
        self.workato_token = input.get("workato_api_token") or ""
        self.master_genie = (input.get("master_genie_handle") or "").strip()
        self.table_id = resolve_table_id(input)
        self.table = Table(self.workato_token, dry_run, self.table_id)
        self.slack = Slack(input.get("slack_bot_token") or "", dry_run)
        self.warnings = []
        resolve_columns(self.workato_token, self.warnings, self.table_id)
        self.click = click
        self.key = click["key"]
        self.result = result
        self.counts = {}
        self.asset_types = []
        self.slack_ids = {}                 # owner email -> Slack ID, one lookup per person
        self._person = None                 # the person who clicked: {name, email}, looked up once

    def person(self):
        """{name, email} of whoever made this call, from Slack. Looked up once per run."""
        if self._person is None:
            self._person = self.slack.user(self.click["user_id"])
        return self._person

    def refuse_if_unauthorized(self):
        """True (after telling the person, politely, and only them) when the authorized_users
        input is set and this person's Slack email isn't in it. Blank = anyone may. If the email
        can't be read the answer is no: a limit that lets people through when it can't check
        isn't one. The reason goes in the warnings, never the address."""
        allowed = parse_emails(self.input.get("authorized_users"))
        if not str(self.input.get("authorized_users") or "").strip():
            return False
        email = str(self.person().get("email") or "").strip().lower()
        if not allowed:
            self.warnings.append("authorized_users is set but holds no email address: nobody "
                                 "is authorized")
        elif not email:
            self.warnings.append("couldn't read the email of Slack user {}: the app needs the "
                                 "users:read and users:read.email scopes".format(
                                     self.click["user_id"]))
        elif email in allowed:
            return False
        else:
            self.warnings.append("Slack user {} is not in authorized_users: refused".format(
                self.click["user_id"]))
        thread = self.click["thread_ts"] or self.click["message_ts"]
        if not self.slack.whisper(self.click["channel"], self.click["user_id"], thread,
                                  NOT_AUTHORIZED):
            self.slack.post(self.click["channel"], thread, "<@{}> {}".format(
                self.click["user_id"], NOT_AUTHORIZED), done_blocks(
                    "<@{}> {}".format(self.click["user_id"], NOT_AUTHORIZED)))
        return True

    def load(self, key, required=True):
        row, error = self.table.find(key) if key else (None, None)
        if error:
            raise StepError(error)
        if row is None and required:
            raise StepError("This setup is already finished or cancelled. "
                            "Type `recipeconfig` to start a new one.")
        return row

    def save(self, row, fields):
        """Write the WHOLE row: every column as just read, with `fields` laid on
        top, so a save never depends on how the table treats columns left out of
        an update. The in-memory row is then brought up to date, so a second save
        in the same run can't put back a value the first one changed."""
        fields = dict(fields, updated_at=now_iso())
        whole = {name: row.get(name) for name, uuid in COLUMNS.items()
                 if uuid and row and name in row}
        whole.update(fields)
        if isinstance(whole.get("forge_state"), dict):
            whole["forge_state"] = fit_state(whole["forge_state"])      # the table keeps what fits; this run keeps all of it
        if not self.table.save(row, whole):
            raise StepError("Could not save: " + "; ".join(self.table.errors))
        if row is not None:
            row.update(fields)

    def part(self, name):
        """What one of Integra's part rows holds (its forge_state JSON); {} if there is none."""
        row = self.load(integra_part_key(self.key, name), required=False)
        try:
            content = json.loads((row or {}).get("forge_state") or "{}")
        except ValueError:
            content = {}
        return content if isinstance(content, dict) else {}

    def save_part(self, name, fields, content):
        """Write one part row (created the first time), with `content` as JSON in
        its forge_state column and `fields` beside it."""
        text = to_column(content)
        if len(text) > COLUMN_LIMIT:
            raise StepError("Integra's {} is too big to keep in the table ({:,} characters, "
                            "a column holds 10,000).".format(name, len(text)))
        key = integra_part_key(self.key, name)
        self.save(self.load(key, required=False),
                  dict(fields, record_type=PART_TYPE, record_key=key, forge_state=text,
                       setup_thread_ts=self.key[len(DRAFT_PREFIX):]))

    def attach_list(self, state):
        """The built skills with the descriptions Integra gave them (in their part rows)."""
        attach = []
        for index, entry in enumerate(state.get("plan") or []):
            if entry.get("state") == "built":
                result = self.part("s{}".format(index)).get("result") or {}
                attach.append({"handle": entry.get("handle"), "name": entry.get("name"),
                               "description": result.get("description", "")})
        return attach

    def projects(self):
        """The project list for the dropdown. An empty list is an error: Slack
        rejects a select with no options, and the step would vanish silently."""
        if not self.workato_token:
            raise StepError("workato_api_token is empty in the function recipe.")
        projects, error = list_projects(self.workato_token)
        if error:
            raise StepError("Could not load Workato projects: " + error)
        if not projects:
            raise StepError("The Workato API returned no projects. Check that the API "
                            "client's role has access to Projects.")
        return projects

    def project_owner(self, project, assets):
        """{name, mention} of a project's owner, found from the version history of its
        first recipe. Done once here, while the project's assets are read, so the genie
        gets the owner inside every question's context instead of calling a skill.
        mention is "<@U...>" when the owner is in Slack, ready to put in a message.
        {} when there is no owner to be had: that is a warning, never a stop -- a version
        author never changes, so what is stored stays right."""
        recipes = [a for a in assets if str(a.get("type") or "").lower() == "recipe"]
        if not recipes:
            return {}
        owner, error = find_owner(self.workato_token, recipes[0].get("id"))
        if error or not owner:
            self.warnings.append("owner of {}: {}".format(project.get("name"), error or (
                "no @{} author in the first {} versions of recipe {}".format(
                    OWNER_EMAIL_DOMAIN, OWNER_MAX_VERSIONS, recipes[0].get("id")))))
            return {}
        email = owner["email"]
        if email not in self.slack_ids:
            self.slack_ids[email], error = self.slack.user_id_by_email(email)
            if error:
                self.warnings.append("owner of {}: {}".format(project.get("name"), error))
        slack_id = self.slack_ids[email]
        return {key: value for key, value in (
            ("name", owner["name"]),
            ("mention", "<@{}>".format(slack_id) if slack_id else "")) if value}

    def resolve_connections(self, row, state, mode="auto", apps=None):
        """Work out which connection each app's skills should use (see choose_connections) and put
        the settled ones in state["connections"]. Returns what the person still has to decide: [] when
        nothing is ambiguous. Never raises: not being able to read the connections is a warning, and
        Integra then picks its own, as it did before. apps (a set of app keys, e.g. {"salesforce"}) limits it
        to those apps: an empty set = no app needs a connection, nothing is read; None = every app."""
        if apps is not None and not apps:
            state["connections"] = {}
            return []
        folders = [p.get("folder_id") for p in _load_list(row.get("workato_projects")) if p.get("folder_id")]
        recipe_ids = [r.get("id") for r in _load_list(row.get("recipes")) if isinstance(r, dict) and r.get("id")]
        used = recipe_connections(self.workato_token, folders, self.warnings, recipe_ids)
        if mode == "auto" and apps is not None:
            listed = list_connections(self.workato_token, self.warnings)
            if listed:
                chosen, ask, none = choose_for_apps(apps, used, listed)
                for app in none:
                    self.warnings.append("connections: no working {} connection (all failed or lost): reconnect one in "
                                         "Workato".format(provider_label(app)))
                state["connections"] = chosen
                return ask
        if not used:
            self.warnings.append("connections: couldn't read which connections the project's recipes use; "
                                 "Integra will pick its own")
            return []
        if apps is not None:
            used = {app: counts for app, counts in used.items() if app in apps}
            if not used:
                state["connections"] = {}
                return []                      # the project's recipes use none for these apps: Integra picks
        chosen, ask = choose_connections(used, list_connections(self.workato_token, self.warnings),
                                         "several" if mode == "ask" else "tie")   # quiet (and auto without a listing)
        asked = {item["provider"] for item in ask}
        state["connections"] = {p: c for p, c in chosen.items() if p not in asked}
        return ask

    def kb_docs(self):
        """The documents on offer: from kb_doc_detail or, when this call wasn't given it,
        from the dropdown already in the clicked message -- so a step re-rendered after a
        mistake keeps its list instead of losing what the person was choosing from."""
        docs = parse_kb_docs(self.input.get("kb_doc_detail"), self.warnings)
        if docs:
            return docs
        for block in self.click["blocks"]:
            if block.get("block_id") == "gc_kb_files":
                return [{"file_name": o["text"]["text"], "file_id": o["value"]}
                        for o in (block.get("element") or {}).get("options") or []]
        return []

    def picked_docs(self, docs):
        """The documents picked in the clicked message, in the order of `docs`, each
        {file_name, file_id}. A pick missing from `docs` keeps the name Slack sent. Slack
        sends no state for a select nobody touched: what the message was rendered with
        (its initial options) is the answer then."""
        on_page = _state(self.click["state"], "gc_kb_files", "gc_kb_files_select")
        if "selected_options" in on_page:
            options = on_page.get("selected_options") or []
        else:
            options = next(((b.get("element") or {}).get("initial_options") or []
                            for b in self.click["blocks"] if b.get("block_id") == "gc_kb_files"),
                           [])
        by_id = {d["file_id"]: d for d in docs}
        picked = {}
        for option in options:
            file_id = option.get("value")
            if file_id and file_id not in picked:
                picked[file_id] = by_id.get(file_id) or {
                    "file_name": (option.get("text") or {}).get("text") or file_id,
                    "file_id": file_id}
        order = {d["file_id"]: i for i, d in enumerate(docs)}
        return sorted(picked.values(), key=lambda d: order.get(d["file_id"], len(order)))

    def create_kb(self, row, name, description):
        """{id, name} of a new knowledge base in the genie's folder (the one Integra builds
        in). StepError, with Workato's reason, when it can't be made."""
        folder_id = self.genie_folder(row)
        if self.dry_run:
            return {"id": "kb-dry-run", "name": name}
        payload = {"name": name, "description": description, "folder_id": str(folder_id),
                   "source_type": KB_SOURCE_TYPE}
        if KB_DATA_SOURCES:
            payload["data_sources"] = KB_DATA_SOURCES
        body, error = _request(KB_URL, _workato_headers(self.workato_token), payload, "POST")
        if error:
            raise StepError("Couldn't create the knowledge base: {}".format(_text(error, 400)))
        body = body if isinstance(body, dict) else {}
        # The knowledge base is the body itself, or sits under "data" (what Workato sends) or "result".
        made = next((v for v in (body, body.get("data"), body.get("result"))
                     if isinstance(v, dict) and v.get("id")), {})
        if not made:
            raise StepError("Couldn't create the knowledge base: no id in the response: {}"
                            .format(_text(json.dumps(body), 200)))
        return {"id": str(made["id"]), "name": made.get("name") or name}

    def attach_kb(self, genie_handle, kb):
        """Put the knowledge base on the genie (Agent Studio API; genie_create has no
        field for one). "" when it is on, otherwise why not."""
        handle = str(genie_handle or "").strip()
        if not handle.startswith("gin-"):
            return "this setup has no genie ID"
        if self.dry_run:
            return ""
        body, error = _request(KB_ASSIGN_URL.format(handle), _workato_headers(self.workato_token),
                               {"knowledge_base_ids": [kb["id"]]}, "POST")
        if error:
            return _text(error, 220)
        listed = [str(k.get("id")) for k in _items(body, "knowledge_bases", "data")
                  if isinstance(k, dict)]
        if listed and kb["id"] not in listed:
            return "Workato did not list it on the genie"
        return ""

    def require_manager(self, row):
        """Only the person who created the genie, or an owner of its projects, may change it."""
        if self.click["user_id"] not in manager_ids(row):
            raise StepError("Only the person who created this genie, or the owner of its "
                            "projects, can change it.")

    def require_creator(self, row):
        """Pause, resume and delete: the person who created the genie, and nobody else."""
        if not is_creator(row, self.click["user_id"]):
            raise StepError("Only the person who created this genie can pause, resume or delete it.")

    def delete_setup_parts(self, setup_key):
        """Delete every part row of this setup (record_type forge_part, its thread stamp, a record_key that starts
        forge:<stamp>:, so nothing else can match). Returns how many went. A failed one is a warning."""
        stamp = str(setup_key or "")[len(DRAFT_PREFIX):] if str(setup_key or "").startswith(DRAFT_PREFIX) else ""
        if not stamp:
            return 0
        rows, error = self.table.search({"$and": [{"record_type": {"$eq": PART_TYPE}},
                                                  {"setup_thread_ts": {"$eq": stamp}}]}, 200)
        if error:
            self.warnings.append("clean-up: " + error)
        deleted = 0
        for found in rows:
            if not str(found.get("record_key") or "").startswith("forge:{}:".format(stamp)):
                continue
            if self.table.delete(found):
                deleted += 1
            else:
                self.warnings.append("clean-up: " + "; ".join(self.table.errors[-1:]))
        return deleted

    def delete_row(self, row):
        """Hard-delete the genie's row from the data table."""
        if not self.table.delete(row):
            raise StepError("Could not delete the row: " + "; ".join(self.table.errors))

    def show(self, text, blocks):
        """Turn the clicked message into `blocks` (a manage card or form)."""
        self.slack.update(self.click["channel"], self.click["message_ts"], text, blocks)

    def doc_key(self, row, file_id):
        return "kbdoc:{}:{}".format(row.get("setup_thread_ts"), file_id)

    def kb_doc_rows(self, row):
        """The documents registered for the genie's knowledge base: [{file_id, file_name, status,
        synced_at, error, record_key}], by name."""
        ts = row.get("setup_thread_ts")
        if not ts:
            return []
        rows, error = self.table.search({"$and": [{"record_type": {"$eq": KB_DOC_TYPE}},
                                                  {"setup_thread_ts": {"$eq": str(ts)}}]}, 100)
        if error:
            self.warnings.append(error)
        docs = []
        for found in rows:
            try:
                content = json.loads(found.get("forge_state") or "{}")
            except ValueError:
                content = {}
            if isinstance(content, dict) and content.get("file_id"):
                docs.append(dict(content, record_key=found.get("record_key")))
        return sorted(docs, key=lambda d: str(d.get("file_name") or "").lower())

    def save_docs(self, row, picked):
        """One table row per picked document, so a resync (and a person, in the table) can see
        exactly what is in the knowledge base. Re-saving keeps an existing sync time."""
        for doc in picked:
            key = self.doc_key(row, doc["file_id"])
            existing = self.load(key, required=False)
            try:
                before = json.loads((existing or {}).get("forge_state") or "{}")
            except ValueError:
                before = {}
            content = {"file_id": doc["file_id"], "file_name": doc.get("file_name") or doc["file_id"],
                       "status": before.get("status") or "pending",
                       "synced_at": before.get("synced_at") or "", "error": ""}
            self.save(existing, {"record_type": KB_DOC_TYPE, "record_key": key,
                                 "setup_thread_ts": str(row.get("setup_thread_ts") or ""),
                                 "status": content["status"], "forge_state": content})

    def mark_docs(self, row, docs, failure):
        """Record the outcome of a sync on each document's row."""
        now = now_iso()
        for doc in docs:
            found = self.load(doc.get("record_key"), required=False)
            if not found:
                continue
            content = {"file_id": doc["file_id"], "file_name": doc.get("file_name"),
                       "status": "failed" if failure else "synced",
                       "synced_at": doc.get("synced_at") or "" if failure else now,
                       "error": _text(failure, 200) if failure else ""}
            self.save(found, {"status": content["status"], "forge_state": content})

    def audit(self, row, what, extra=None):
        """A row in the table for every change made from the manage card: who, what, when. `extra` is kept with it
        (the instructions editor keeps the old and new text of a part, so a change can be put back). Returns the row's key,
        or "" when it could not be written."""
        key = "audit:{}:{}".format(now_iso(), len(self.table.written))
        try:
            self.save(None, {"record_type": AUDIT_TYPE, "record_key": key,
                             "setup_thread_ts": str(row.get("setup_thread_ts") or ""),
                             "creator_id": self.click["user_id"], "status": "logged",
                             "forge_state": dict({"genie": row.get("record_key"), "by": self.click["user_id"],
                                                  "what": what, "at": now_iso()}, **(extra or {}))})
        except StepError as exc:
            if not extra:
                raise
            self.warnings.append("audit: " + _text(str(exc), 160))
            return ""
        return key

    def read_instructions(self, handle):
        """(text, error): the genie's instructions as Workato has them now."""
        handle = str(handle or "").strip()
        if not handle.startswith("gin-"):
            return "", "this setup has no genie ID"
        if self.dry_run:
            return "", "dry run"
        body, error = _request(GENIE_API_URL.format(handle), _workato_headers(self.workato_token))
        if error:
            return "", _text(error, 200)
        body = body if isinstance(body, dict) else {}
        found = next((v for v in (body, body.get("data"), body.get("result"))
                      if isinstance(v, dict) and "instructions" in v), None)
        if found is None:
            return "", "Workato sent no instructions for the genie"
        return str(found.get("instructions") or ""), ""

    def attached_skills(self, handle):
        """(the skills attached to this genie as Workato lists them, error)."""
        handle = str(handle or "").strip()
        if self.dry_run:
            return [], "dry run"
        found, headers = [], _workato_headers(self.workato_token)
        for page in range(1, 21):
            body, error = _request(WORKATO_API + "/agentic/skills?per_page=50&page={}".format(page), headers)
            if error:
                return [], _text(error, 200)
            batch = _items(body, "data")
            found += [r for r in batch if any((g.get("genie_id") if isinstance(g, dict) else g) == handle for g in (r.get("genies") or []))]
            if len(batch) < 50:
                return found, ""
        return found, "more skills than can be read to the end"

    def write_instructions(self, handle, new, before):
        """"" when the instructions were written and read back equal, otherwise why not. It writes only when the text in
        Workato is still `before` (nobody changed it in between), and never an empty text."""
        if not str(new or "").strip():
            return "the new instructions would be empty"
        now, error = self.read_instructions(handle)
        if error:
            return "couldn't read the instructions again before writing: " + error
        if now != before:
            return "the instructions were changed in Workato a moment ago; open the editor again"
        _body, error = _request(GENIE_API_URL.format(handle), _workato_headers(self.workato_token),
                                {"instructions": new}, "PUT")
        if error:
            return _text(error, 220)
        after, error = self.read_instructions(handle)
        if error or after != new:
            return "Workato did not keep the new text" + (": " + error if error else "")
        self.read_back = after                 # what Workato returned after the write: shown to verify it
        return ""

    def notify_managers(self, row, text):
        """A direct message to whoever manages the genie. Best effort."""
        for user_id in manager_ids(row):
            self.slack.dm(user_id, text)

    def update_genie_description(self, handle, text):
        """Set the genie's description in Workato. "" when it took it, otherwise why not."""
        handle = str(handle or "").strip()
        if not handle.startswith("gin-"):
            return "this setup has no genie ID"
        if self.dry_run:
            return ""
        _body, error = _request(GENIE_API_URL.format(handle), _workato_headers(self.workato_token),
                                {"description": _text(" ".join(text.split()), 500)}, "PUT")
        return _text(error, 220) if error else ""

    def update_genie_instructions(self, handle, kb):
        """Tell a live genie to use its knowledge base: its instructions are read, the
        knowledge-base section is put in (see with_kb_section) and they are written back. Never
        writes unless the current instructions could be read. "" when done, otherwise why not."""
        handle = str(handle or "").strip()
        if not handle.startswith("gin-"):
            return "this setup has no genie ID"
        if self.dry_run:
            return ""
        headers = _workato_headers(self.workato_token)
        body, error = _request(GENIE_API_URL.format(handle), headers)
        if error:
            return "couldn't read the genie's instructions: " + _text(error, 200)
        body = body if isinstance(body, dict) else {}
        found = next((v for v in (body, body.get("data"), body.get("result"))
                      if isinstance(v, dict) and "instructions" in v), None)
        if found is None:
            return "Workato sent no instructions for the genie, so none were changed"
        current = found.get("instructions") or ""
        updated = with_kb_section(current, kb)
        if updated == current:
            return ""
        _body, error = _request(GENIE_API_URL.format(handle), headers,
                                {"instructions": updated}, "PUT")
        return _text(error, 220) if error else ""

    def start_integra(self, row, fresh):
        """Post the building card and hand the recipe Integra's first job.
        fresh=True starts over at the plan; False resumes where it stopped."""
        if not COLUMNS.get("forge_state"):
            raise StepError("The genie_console data table needs a text column named "
                            "forge_state, where Integra's progress is kept. Add it, then "
                            "click the button again.")
        previous = integra_state(row)
        state = {} if fresh else dict(previous)
        if not state.get("job") or state.get("job") == JOB_DONE:
            state = {"job": JOB_PLAN}
        state.pop("retry_count", None)
        state.pop("retry_error", None)
        if not fresh and state["job"] == JOB_GENIE and not state.get("add_to"):
            state["retry_create"] = True
        for kept in ("kb", "skill_mode", "additional_channels", "add_to", "existing"):
            if previous.get(kept):      # set before Integra starts; a fresh start keeps them
                state[kept] = previous[kept]
        if (skill_mode(state) == SKILLS_NONE and not state.get("add_to")
                and state["job"] == JOB_PLAN):
            if data_table_skills_mode(self.input.get("data_table_skills")) == "on" \
                    and _load_list(row.get("data_tables")):
                # "No skills" skips project-specific lookups, but a genie still needs a way to
                # read its own data tables (see DATA_TABLE_SKILLS_DEFAULT): plan, scoped to data
                # tables only, and build whatever comes back with no picker.
                state["data_tables_only"] = True
            else:
                # No skills asked for on the details step: nothing to plan, go to the genie.
                state.update({"job": JOB_GENIE, "plan": [], "next": 0})
        state["folder_id"] = state.get("folder_id") or self.genie_folder(row)
        shared = bool(str(self.input.get("forge_folder_id") or "").strip()) \
            and folder_mode(self.input.get("folder_mode")) == "shared"
        if not state.get("add_to") and not shared:
            # (Not when forge_folder_id names a shared folder, the genie console folder: it also
            # holds the console's own recipes and other genies' skills, and stopping "every running
            # recipe" there would switch the console off. A new genie's recipes aren't running anyway.)
            # Integra's edits to a running recipe can only be saved as a draft, which
            # nobody would ever publish. Stop the folder's recipes first so every
            # push lands live; Confirm starts them again. (Skills added to a live genie
            # are new recipes, so its running ones are left alone.)
            self.stop_folder_recipes(state["folder_id"])
        self.save(row, {"status": STATUS_BUILDING, "forge_state": state})
        self.post_building_card(row, state)

    def post_building_card(self, row, state):
        """A fresh building card, then the first job (or the next one) for the recipe's loop."""
        self.post("Integra is building {}".format(row.get("genie_name")),
                  building_blocks(row, state, detail=fail_detail_mode(self.input.get("fail_detail")) == "on"))
        state["card_ts"] = self.result["posted_ts"]     # forge_next / forge_result find it here
        state["card_channel"] = self.click["channel"]
        state["card_thread_ts"] = self.click["thread_ts"] or self.click["message_ts"]
        self.save(row, {"forge_state": state})
        self.next_integra_job(row, state, self.result["posted_ts"])

    def next_integra_job(self, row, state, card_ts):
        shared = []
        handle = str(self.input.get("analyst_skill_handle") or "").strip()
        no_skills = skill_mode(state) == SKILLS_NONE and not state.get("add_to")
        always = analyst_skill_always_mode(self.input.get("analyst_skill_always")) == "on"
        want_shared = always or not no_skills   # "No skills" skips the shared analyst skill
                                                # too, unless `always` is on
        if want_shared and handle.startswith("skl-"):
            shared.append({"handle": handle, "name": ANALYST_SKILL_NAME})
        elif want_shared:
            self.warnings.append("analyst_skill_handle is empty: the new genie can look up "
                                 "records but can't ask about recipes, jobs or tables")
        job, spec, attach, notes = state.get("job"), None, [], ""
        if job == JOB_SKILL:
            spec = self.part("s{}".format(state.get("next", 0))).get("spec")
            if not spec:
                raise StepError("Integra's plan for skill {} is no longer in the table. Type "
                                "`recipeconfig` to start again.".format(state.get("next", 0) + 1))
        elif job == JOB_GENIE:
            attach = self.attach_list(state)
            notes = self.part("notes").get("text", "")
        history = ()
        if job == JOB_SKILL and not state.get("fixing") and state.get("next", 0) in (state.get("py_tried") or []):
            history = (self.part("f{}".format(state.get("next", 0))) or {}).get("history") or ()
        task = integra_task(row, self.key, state, shared, spec, attach, notes,
                            naming=skill_naming_mode(self.input.get("skill_naming")) == "simple",
                            connections=state.get("connections"),
                            fields=skill_fields_mode(self.input.get("skill_fields")) == "all",
                            digest=plan_digest_for(self, row, state), history=history,
                            ask_questions=hello_questions_mode(self.input.get("hello_questions")) == "on")
        if job == JOB_SKILL and state.get("fixing"):
            task = integra_fix_task(task, spec, self.part("f{}".format(state.get("next", 0))), state["fixing"])
        self.result.update({
            "call_forge": True,
            "forge_job": state.get("job"),
            "forge_message_ts": card_ts,
            "genie_folder_id": str(state.get("folder_id") or ""),
            "forge_task_instructions": task,
        })

    def retry_integra(self, row, state, error):
        """Keep the current job and return it to the recipe's existing repeat loop."""
        retry_count = state.get("retry_count", 0)
        _kind, allowed, hint = classify_failure(error, self.input.get("integra_retry"))
        if retry_count >= allowed:
            return self.integra_failed(row, state, failure_text(error, retry_count, hint))
        error = _text(" ".join(str(error).split()), 800)
        state.update(retry_count=retry_count + 1, retry_error=error)
        if state.get("job") == JOB_GENIE and not state.get("add_to"):
            state["retry_create"] = True
        try:
            self.save(row, {"status": STATUS_BUILDING, "forge_state": state})
            self.next_integra_job(row, state, self.click["message_ts"])
        except StepError as exc:
            return self.integra_failed(row, state, "{}\nCould not prepare the retry: {}".format(error, exc))
        self.result["field_error"] = error
        text = "Automatic retry {}/{} for {}".format(state["retry_count"], INTEGRA_MAX_RETRIES,
                                                     row.get("genie_name"))
        blocks = building_blocks(row, state, detail=fail_detail_mode(self.input.get("fail_detail")) == "on")
        if not self.slack.update(self.click["channel"], self.click["message_ts"], text, blocks):
            self.slack.post(self.click["channel"], self.click["thread_ts"], text, blocks)
        return "build"

    def integra_failed(self, row, state, error):
        """Stop the loop and show the failure even if the original card can't be edited."""
        self.result["call_forge"] = False
        try:
            self.save(row, {"status": STATUS_BUILD_FAILED, "forge_state": state})
        except StepError as exc:
            error += "\nCould not save the failed build state: {}".format(exc)
        self.result["field_error"] = error
        title = "Integra couldn't finish building {}.".format(row.get("genie_name"))
        blocks = build_failed_blocks(self.key, row, error, integra_progress(state, stopped=True))
        self.result["updated_message"] = self.slack.update(self.click["channel"], self.click["message_ts"], title, blocks)
        if self.result["updated_message"]:
            self.notify_creator(row, "{} {}".format(title, _link("", _text(error, 400))))
        else:
            blocks = done_blocks(_mention(row) + title) + blocks
            self.result["posted_ts"] = self.slack.post(self.click["channel"], self.click["thread_ts"],
                                                       _mention(row) + title, blocks)
        return "build"

    def genie_folder(self, row):
        """The folder Integra builds in: "Genie - <name>" inside the first chosen
        project (forge_folder_id overrides it)."""
        override = str(self.input.get("forge_folder_id") or "").strip()
        if override and folder_mode(self.input.get("folder_mode")) == "shared":
            self.result["genie_folder_id"] = override
            return override
        projects = _load_list(row.get("workato_projects"))
        if override:
            parent, parent_name = override, "the folder " + override
        elif projects and projects[0].get("folder_id"):
            parent, parent_name = projects[0]["folder_id"], projects[0].get("name")
        else:
            raise StepError("No project folder to build the genie in. Pick a project again.")
        name = GENIE_FOLDER_NAME.format(row.get("genie_name"))
        if self.dry_run:
            folder_id = "dry-run-folder"
        else:
            folder_id, error = ensure_folder(self.workato_token, parent, name)
            if error:
                raise StepError("Could not create the folder '{}' in {}: {}. The API client "
                                "needs the Folders privilege.".format(name, parent_name, error))
        self.result["genie_folder_id"] = str(folder_id)
        return folder_id

    def stop_folder_recipes(self, folder_id):
        """Stop every running recipe in the genie's own folder (never anywhere
        else). A failure is a warning, not a stop: Integra rebuilds any skill that
        still comes back as a draft."""
        stopped = []
        if self.dry_run or not str(folder_id).isdigit():
            self.result["recipes_stopped"] = stopped
            return
        headers = _workato_headers(self.workato_token)
        for page in range(1, PROJECT_PAGES + 1):
            body, error = _request(FOLDER_RECIPES_URL.format(folder_id, page), headers)
            if error:
                self.warnings.append("list folder recipes: " + error)
                break
            batch = _items(body, "items", "result", "data")
            for recipe in batch:
                if recipe.get("running") and str(recipe.get("folder_id", folder_id)) == str(folder_id):
                    _body, error = _request(RECIPE_STOP_URL.format(recipe.get("id")), headers, {}, "PUT")
                    if error:
                        self.warnings.append("stop recipe {}: {}".format(recipe.get("id"), error))
                    else:
                        stopped.append(str(recipe.get("id")))
            if len(batch) < 100:
                break
        self.result["recipes_stopped"] = stopped

    def start_genie(self, handle):
        """Start the genie (Agent Studio API). "" when it was started, otherwise why
        not. A genie is created stopped and can't answer until it is started; the
        API client's role needs the Genies "Start/Stop" privilege on its project."""
        handle = str(handle or "").strip()
        if not handle.startswith("gin-"):
            return "this setup has no genie ID"
        if self.dry_run:
            return ""
        headers = _workato_headers(self.workato_token)
        body, error = _request(GENIE_START_URL.format(handle), headers, None, "POST")
        if error and "already started" in error.lower():
            # Workato answers 422 "<name> is already started" when the genie is running: that
            # is the state we want, not a failure (Integra, or Workato, may have started it).
            self.warnings.append("genie {} was already started: nothing to do".format(handle))
            return ""
        if error:
            return _text(error, 220)
        if isinstance(body, dict) and body.get("success") is False:
            return "Workato did not start it"
        # For the job log only: what Workato now says the genie's state is.
        after, _error = _request(GENIE_API_URL.format(handle), headers)
        self.warnings.append("started genie {}; Workato now reports its state as {!r}".format(
            handle, (after or {}).get("state") if isinstance(after, dict) else None))
        return ""

    def detach_skills(self, genie_handle, skills):
        """(removed, [(skill, reason)]). Workato's remove_skills takes skill IDs and answers with
        the skills still on the genie, so each is tried by its handle, then by its recipe ID,
        and counts as removed when its name is no longer in that answer."""
        handle = str(genie_handle or "").strip()
        removed, failed = [], []
        headers = _workato_headers(self.workato_token)
        for skill in skills:
            if self.dry_run:
                removed.append(skill)
                continue
            why = "this setup has no genie ID" if not handle.startswith("gin-") else ""
            for candidate in (skill.get("handle"), skill.get("recipe_id")) if not why else ():
                if not candidate:
                    continue
                body, error = _request(GENIE_REMOVE_SKILLS_URL.format(handle), headers,
                                       {"skill_ids": [str(candidate)]}, "POST")
                if error:
                    why = _text(error, 120)
                    continue
                left = [str(k.get("name") or "") for k in _items(body, "skills")
                        if isinstance(k, dict)]
                if skill.get("name") not in left:
                    removed.append(skill)
                    break
                why = "still on the genie after using {}".format(candidate)
            else:
                failed.append((skill, why or "no skill ID"))
        return removed, failed

    def stop_recipes(self, skills):
        """Stop the recipes of skills taken off a genie. Best effort."""
        for skill in skills:
            recipe_id = str(skill.get("recipe_id") or "").strip()
            if recipe_id.isdigit() and not self.dry_run:
                _body, error = _request(RECIPE_STOP_URL.format(recipe_id),
                                        _workato_headers(self.workato_token), {}, "PUT")
                if error:
                    self.warnings.append("stop recipe {}: {}".format(recipe_id, error))

    def start_recipes(self, skills):
        """(started recipe ids, failed recipe names). Starting a running recipe
        is harmless, so every skill is started on every Confirm."""
        started, failed = [], []
        drafts = {id(s) for s in draft_skills(skills)}
        for skill in skills:
            recipe_id = str(skill.get("recipe_id") or "").strip()
            if id(skill) in drafts:
                # Starting it would start the last saved version, not Integra's work.
                failed.append("{} (draft: click Save in the recipe first)".format(
                    skill.get("name") or recipe_id))
                continue
            if not recipe_id.isdigit():
                failed.append(skill.get("name") or skill.get("handle") or "?")
                continue
            if self.dry_run:
                started.append(recipe_id)
                continue
            _body, error = _request(RECIPE_START_URL.format(recipe_id),
                                    _workato_headers(self.workato_token), {}, "PUT")
            if error:
                self.warnings.append("start recipe {}: {}".format(recipe_id, error))
                failed.append(skill.get("name") or recipe_id)
            else:
                started.append(recipe_id)
        return started, failed

    def post(self, text, blocks, attachments=None):
        ts = self.slack.post(self.click["channel"],
                             self.click["thread_ts"] or self.click["message_ts"],
                             text, blocks, attachments)
        if not ts:
            raise StepError("Could not post the next step: " +
                            ("; ".join(self.slack.errors) or "no ts returned"))
        self.result["posted_ts"] = ts

    def notify_creator(self, row, text):
        """A new message mentioning whoever started the setup. Best effort: the
        card above already shows the outcome, so a failed post is only a warning."""
        text = _mention(row) + text
        self.slack.post(self.click["channel"],
                        self.click["thread_ts"] or self.click["message_ts"],
                        text, done_blocks(text))

    def done(self, text):
        """The clicked message becomes a one-line record of the answer; any
        attachment on it (the confirm summary) is removed with it."""
        self.result["updated_message"] = self.slack.update(
            self.click["channel"], self.click["message_ts"], text, done_blocks(text), [])

    def rerender(self, error, blocks):
        self.result["field_error"] = error
        self.slack.update(self.click["channel"], self.click["message_ts"], error, blocks)


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    global MANAGE_KB_ADD
    MANAGE_KB_ADD = manage_kb_mode(input.get("manage_kb")) == "on"
    global MANAGE_INSTRUCTIONS
    MANAGE_INSTRUCTIONS = edit_instructions_mode(input.get("edit_instructions")) == "on"
    global MANAGE_LIFECYCLE, MANAGE_VIEWER
    MANAGE_LIFECYCLE = lifecycle_mode(input.get("lifecycle")) == "on"
    MANAGE_VIEWER = ""                  # set once the click is read, just below
    parse_warnings = []
    click = read_click(input, parse_warnings)
    action = click["action_id"]
    MANAGE_VIEWER = click["user_id"]
    result = {"ok": False, "error": "", "action": action, "step": "",
              "total_steps": len(STEPS), "remaining": len(STEPS), "record_key": click["key"],
              "field_error": "", "posted_ts": "", "updated_message": False,
              "recipe_count": 0, "lookup_table_count": 0, "data_table_count": 0,
              "asset_types": [], "rows_written": 0, "warnings": [], "blocks_json": "",
              # Integra hand-off: when call_forge is true the function recipe runs
              # Assign task to genie (Integra) with forge_task_instructions, then
              # calls this step again with action = forge_result.
              "call_forge": False, "forge_task_instructions": "", "forge_message_ts": "",
              "forge_job": "", "genie_handle": "", "genie_folder_id": "", "skills_count": 0,
              "recipes_started": [], "recipes_stopped": [],
              # The knowledge base made on the kb step, and attached on Confirm.
              "kb_id": "", "kb_name": "",
              # Document hand-off: when call_kb_attach is true this pass is for attaching
              # the documents in selected_kb_file to kb_id. The function recipe does that,
              # then calls this step again with action = kb_attach_result.
              "call_kb_attach": False, "selected_kb_file": [],
              # The daily sync: the genies to visit (one kb_resync call each).
              "sync_keys": []}

    handler = HANDLERS.get(action)
    if handler is None:
        # Picking a value in a select fires a click too; only Submit matters.
        result.update({"ok": True, "step": "ignored"})
        return result
    if action != "start" and action not in KEY_FREE_ACTIONS \
            and action != ACTION_KB_ATTACH_RESULT and not click["key"].startswith(DRAFT_PREFIX):
        result["error"] = "button value is not a draft key: {!r}".format(click["key"])
        return result

    ctx = Context(input, click, result)
    if action in ("start", ACTION_NEW) and ctx.refuse_if_unauthorized():
        # Only the entrances to making a genie are guarded; nothing is saved or posted to the
        # thread for someone who isn't allowed. (Managing a genie has its own check.)
        result.update({"ok": True, "step": "refused", "warnings": parse_warnings + ctx.warnings
                       + ctx.slack.errors, "channel": click["channel"],
                       "thread_ts": click["thread_ts"] or click["message_ts"]})
        return result
    loading = LOADING_TEXT.get(action)
    if loading and click["blocks"] and click["message_ts"]:
        # First thing, before any slow call: the person sees their click land.
        ctx.slack.update(click["channel"], click["message_ts"], loading,
                         loading_blocks(click["blocks"], loading))
    plain_update, touched = ctx.slack.update, []

    def watched_update(channel, ts, *args, **kwargs):
        if ts == click["message_ts"]:
            touched.append(ts)
        return plain_update(channel, ts, *args, **kwargs)
    ctx.slack.update = watched_update                      # notes whether the handler changed the clicked message
    try:
        step = handler(ctx)
        result["ok"] = True
        if loading and click["blocks"] and click["message_ts"] and not touched \
                and any("duplicate" in str(w) for w in ctx.warnings):
            # a click the console ignored as a duplicate: put the message back as it was, without the loading line
            plain_update(click["channel"], click["message_ts"], "Already done",
                         [b for b in click["blocks"] if not is_loading_line(b)])
    except StepError as exc:
        step = "error"
        result["error"] = str(exc)
        if loading and click["blocks"] and click["message_ts"]:
            # Put the step back as it was, buttons and all, so it can be retried.
            ctx.slack.update(click["channel"], click["message_ts"],
                             "Try again", click["blocks"])
        ctx.slack.post(click["channel"], click["thread_ts"] or click["message_ts"],
                       str(exc), done_blocks(":warning: " + str(exc)))

    done = len(STEPS) if step in ("active", "cancelled") else (
        STEPS.index(step) if step in STEPS else 0)
    result.update({
        "step": step,
        "remaining": len(STEPS) - done,
        "record_key": result["record_key"] if step == "active" else ctx.key or click["key"],
        "recipe_count": ctx.counts.get("recipes", 0),
        "lookup_table_count": ctx.counts.get("lookup_tables", 0),
        "data_table_count": ctx.counts.get("data_tables", 0),
        "asset_types": ctx.asset_types,
        "rows_written": len(ctx.table.written),
        "warnings": parse_warnings + ctx.warnings + ctx.table.errors + ctx.slack.errors,
        "blocks_json": json.dumps(ctx.slack.last_blocks),
        # Where the setup is happening, so the forge_result call can be mapped
        # entirely from this step's outputs.
        "channel": click["channel"],
        "thread_ts": click["thread_ts"] or click["message_ts"],
    })
    return result


if __name__ == "__main__":
    # Dry run of the first step against real APIs: nothing is posted or written.
    print(json.dumps(main({
        "action": sys.argv[1] if len(sys.argv) > 1 else "start",
        "workato_api_token": os.environ.get("WORKATO_API_TOKEN", ""),
        "slack_bot_token": os.environ.get("SLACK_BOT_TOKEN", ""),
        "channel": os.environ.get("SLACK_CHANNEL", "C0A3PGRT3EX"),
        "user_id": os.environ.get("SLACK_USER", "U038ZCDAY6P"),
        "message_ts": "1792082384.030959",
        "dry_run": "true",
    }), indent=2))
