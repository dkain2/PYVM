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
    "hint": "ask (default) matches the Slack message. reply sends the final answer. feedback handles Good / Bad. click handles an Integra button. jira_done posts the Jira ticket's link once the function recipe made it. review_prepare accepts the first answer. review_advance processes one review response."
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
    "hint": "dev or prod: which genie_console table to read and write (same columns in both). Blank = dev, the table this step has always used -- the production recipe must set this to prod explicitly. Map it from a project property or environment variable, not a fixed value, so the same recipe reads dev in dev and prod in prod with no manual change after deployment. Overridden by table_id if that is also set. Must match the env given to the builder and click recipes, or they will read and write different tables."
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
    "hint": "Optional. ID of the genie_console data table (as it appears in the table's URL in Workato), overriding env entirely. Blank = use env instead. Point it at a one-off table (e.g. a sandbox copy) without a code change. Must match the table_id given to the builder and click recipes, or they will read and write different tables."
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
    "hint": "Workato API client token. Needed to read and write the genie_console table, and, when owner_lookup = live, to read a project's recipes to find its owner."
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
    "hint": "Bot token (xoxb-...) used to post, update and look up Slack users. Scopes: chat:write, users:read, users:read.email; usergroups:read as well if fallback_team is a user group handle."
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
    "hint": "true = read only: nothing is posted to Slack or written to the table. Leave blank in production."
  },
  {
    "control_type": "text",
    "label": "text",
    "type": "string",
    "name": "text",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "text"
    },
    "hint": "ask: the Slack message text. Map the trigger's text."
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
    "hint": "ask: the Slack channel ID. Map the trigger's channel. feedback: only needed when payload is not mapped (read from it instead)."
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
    "hint": "ask: the thread the message was posted in, if any. Map the trigger's thread_ts; blank for a top-level message. Also used, when reply_thread_ts is blank, as the thread the reply call posts and saves the conversation in."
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
    "hint": "Used, when reply_thread_ts and thread_ts are both blank, as the thread the reply call posts in (a reply to a top-level message threads off that message). feedback: only needed when payload is not mapped (the clicked message's ts)."
  },
  {
    "control_type": "text",
    "label": "subtype",
    "type": "string",
    "name": "subtype",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "subtype"
    },
    "hint": "ask: map the trigger's message subtype, if any. bot_message, message_changed, message_deleted, channel_join, channel_leave and thread_broadcast are all skipped -- never a question to answer."
  },
  {
    "control_type": "text",
    "label": "bot_id",
    "type": "string",
    "name": "bot_id",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "bot_id"
    },
    "hint": "ask: map the trigger's bot_id. Any value here skips the message -- a genie's own reply must never trigger itself again."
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
    "hint": "ask: the Slack member ID who sent the message (map the trigger's user); looked up and sent to the genie as asker_slack_id / asker_name / asker_email. reply: who to credit as creator_id on a new conversation row. feedback: only needed when payload is not mapped (who clicked)."
  },
  {
    "control_type": "text",
    "label": "channel_type",
    "type": "string",
    "name": "channel_type",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "channel_type"
    },
    "hint": "ask: the Slack message's channel_type from the trigger. im = a direct message. Only used with direct_genie_handle."
  },
  {
    "control_type": "text",
    "label": "direct_genie_handle",
    "type": "string",
    "name": "direct_genie_handle",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "direct_genie_handle"
    },
    "hint": "ask: handle (gin-...) of one generic genie that answers people talking to the app itself: a direct message, an @mention, or a reply in a thread it is already answering. No channel setup is needed; the workspace is searched first so the genie can pin down the recipe or ask which one is meant. Blank = off, the channel genies only (as before)."
  },
  {
    "control_type": "text",
    "label": "voice_clips",
    "type": "string",
    "name": "voice_clips",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "voice_clips"
    },
    "hint": "Optional, with direct_genie_handle. on (the default; blank = on) or off. on: a Slack audio or video clip sent to the app is answered: the step waits for Slack's own transcript, shows what it heard and treats it as the question. Needs files:read and the conversation's history scope. off: a message with no text is ignored."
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
    "hint": "Optional. styled (the default), simple, new, vivid or old. styled: a title and status for the recipe, one block per point (emojis set by emoji_amount), long field lists in a box. If Slack rejects a look, a plainer one is sent instead. Needed on both the ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "flow_pdf",
    "type": "string",
    "name": "flow_pdf",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "flow_pdf"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: asked for a flow diagram, the answer is followed by a PDF of it in the thread (needs the Slack app's files:write scope). Needed on the reply call."
  },
  {
    "control_type": "text",
    "label": "udemy_offer",
    "type": "string",
    "name": "udemy_offer",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_offer"
    },
    "hint": "Optional. off (the default; blank = off) or on. Udemy's Workato is checked by itself when Coursera's has nothing either way. on: also put the line asking whether the question was about Udemy under Coursera's first answer. Needed on the reply call."
  },
  {
    "control_type": "text",
    "label": "direct_notes",
    "type": "string",
    "name": "direct_notes",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "direct_notes"
    },
    "hint": "Optional. short (the default; blank = short) or full. short: a direct question carries only the notes the genie needs (who is asking, what the app read, the markers, safety). full: every note, as before. Needed on the ask call."
  },
  {
    "control_type": "text",
    "label": "usage_answers",
    "type": "string",
    "name": "usage_answers",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "usage_answers"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: which recipe used the most tasks, failed or ran the most is answered by the app from the recipe list's lifetime counts, with no genie. off: it goes to the genie. Needed on the ask call."
  },
  {
    "control_type": "text",
    "label": "quick_answers",
    "type": "string",
    "name": "quick_answers",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "quick_answers"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: a simple question (when, what time, how often, is it running, who owns it, how many) gets one or two sentences; extra sections are cut unless the answer says it is not sure. off: the old behaviour. Needed on both the ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "emoji_amount",
    "type": "string",
    "name": "emoji_amount",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "emoji_amount"
    },
    "hint": "Optional. key (the default; blank = key), light or full. key: emojis at the important points: the answer line's verdict (failed, stopped, at risk, working) or topic, and up to 6 points or headings (warning, failure, next step, a system's logo, or the point's topic), each emoji once. light: a few, only for a warning, a failure or the next step, none on a short answer. full: the old behaviour, an emoji on every heading and point. Needed on both the ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "table_rows",
    "type": "string",
    "name": "table_rows",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "table_rows"
    },
    "hint": "Optional. relevant (the default; blank = relevant), all or off. relevant: only the rows the question is about. A data table with no such row goes to the genie as its columns, size and row names only. Under the answer, the app adds only the matching rows; the whole table only when asked for it whole ('show me the whole table', 'list all rows', or 'which objects are in the table?'). all: the old way, first rows to the genie and the whole table under the answer. off: no rows added under the answer. Ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "short_sentences",
    "type": "string",
    "name": "short_sentences",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "short_sentences"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: the genie is asked for short sentences, one idea each, about 15 words at most. Ask call."
  },
  {
    "control_type": "text",
    "label": "inline_code",
    "type": "string",
    "name": "inline_code",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "inline_code"
    },
    "hint": "Optional. names (the default; blank = names), bold or code. names: a short plain word or phrase shows in bold, an identifier (SBQQ__NetTotal__c, Product.NetsuiteId__c, isClosed, a SKU or record id) and anything that looks like code keep the red code style. bold: every plain name is bold, as before 2026-12-16. code: the old way. Reply call."
  },
  {
    "control_type": "text",
    "label": "heading_marks",
    "type": "string",
    "name": "heading_marks",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "heading_marks"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: a line that is only a short bold phrase is a heading and gets its mark (emoji_amount key or light), and with key a paragraph that opens with what could not be checked gets a warning mark. off: the old way. Reply call."
  },
  {
    "control_type": "text",
    "label": "analysis_scope",
    "type": "string",
    "name": "analysis_scope",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "analysis_scope"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: with answer_scope strict, an error analysis of a run the app read has its Fix, where-it-fails, impact and history cut unless the question asks for them, and a cut part ends at a sentence, never in a dangling **. off: the old way. Reply call."
  },
  {
    "control_type": "text",
    "label": "udemy_digest",
    "type": "string",
    "name": "udemy_digest",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_digest"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: a failed run's own error message (error_parts) is read, and a question for Udemy's genie carries a short failure_digest (the alert's text and each job's cause) that is kept when the URL is cut. off: the old way. Reply call."
  },
  {
    "control_type": "text",
    "label": "dividers",
    "type": "string",
    "name": "dividers",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "dividers"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: a divider line before every heading and every labelled point in the styled look. off: one divider before the points, as before. Reply call."
  },
  {
    "control_type": "text",
    "label": "job_detail",
    "type": "string",
    "name": "job_detail",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "job_detail"
    },
    "hint": "Optional. sections (the default; blank = sections), long or old. sections: an error someone asks to elaborate comes in six short parts: In plain words, Business impact, What happened step by step (a tick, cross or white dot on each step, at most twelve), Root cause with up to three evidence points, How to fix it (who does what, at most four), After the fix (safe to reprocess?) with a one-line confidence. long: the same six parts with no length limits (before 2026-12-13). old: short labelled points. Ask call only."
  },
  {
    "control_type": "text",
    "label": "redact",
    "type": "string",
    "name": "redact",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "redact"
    },
    "hint": "Optional. on (the default) or off. on: the genie is told never to write out a credential (SECRETS_NOTE), and redact_text() wipes anything that looks like one from the question, the answer, the genie's error and the warnings before anything is posted. off: the old behaviour, nothing wiped. Needed on both the ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "file_links",
    "type": "string",
    "name": "file_links",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "file_links"
    },
    "hint": "Optional. allow (the default) or redact. allow: a Workato file download link (file-storage.workato.com/sharing/files?sign=...) in the genie's answer is shown whole, and the genie is told to write it out. Anyone with the link can download the file until it expires. redact: the old behaviour, the sign= value is replaced with [REDACTED]. Needed on both the ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "bold",
    "type": "string",
    "name": "bold",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "bold"
    },
    "hint": "Optional. on (the default) or off. on: *bold* in the answer becomes **bold** in the new look's markdown blocks (and in table cells), and the genie is asked for bold on what matters, backticks on code. off: the old behaviour; the old look is not affected either way. Needed on both the ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "table_emoji",
    "type": "string",
    "name": "table_emoji",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "table_emoji"
    },
    "hint": "Optional. render (the default), strip or off. Slack table cells never turn :name: into an emoji. render: emojis are taken out of a table's header row, and :name: in the other rows becomes a real emoji (so a status tick still shows); if Slack rejects that, the message is resent without them. strip: no emojis anywhere in a table. off: the old behaviour, :name: shown as text. Reply call only."
  },
  {
    "control_type": "text",
    "label": "kb_note",
    "type": "string",
    "name": "kb_note",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "kb_note"
    },
    "hint": "Optional. on (the default) or off. on: when the genie's row has a knowledge base, the task carries it (name / about / use_when) with a note to check it before answering. off: the task is sent exactly as it was. No knowledge base on the row = no change either way. Needed on the ask call."
  },
  {
    "control_type": "text",
    "label": "kb_mention",
    "type": "string",
    "name": "kb_mention",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "kb_mention"
    },
    "hint": "Optional. hide (the default) or say. hide: the genie never tells people its answer came from its knowledge base. say: the old note, which lets it say so. Needed on the ask call."
  },
  {
    "control_type": "text",
    "label": "ids_note",
    "type": "string",
    "name": "ids_note",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "ids_note"
    },
    "hint": "Optional. auto (the default) or off. auto: every persona except developer is told to use names, not recipe / job / connection ids, in its answer. off: no such note (the old behaviour). Needed on the ask call."
  },
  {
    "control_type": "text",
    "label": "offers_note",
    "type": "string",
    "name": "offers_note",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "offers_note"
    },
    "hint": "Optional. on (the default) or off. on: the genie is told not to offer a lookup or action it has no skill for, and not to close with an offer at all. off: no such note (the old behaviour). Needed on the ask call."
  },
  {
    "control_type": "text",
    "label": "thread_start",
    "type": "string",
    "name": "thread_start",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thread_start"
    },
    "hint": "Optional. on (the default) or off. on: a message that is only the keyword (the hello card) saves its thread as a conversation, so people can reply in the thread without the keyword. off: nothing is saved, so a keyword-only message is not followed up (the old behaviour). Needed on the ask call."
  },
  {
    "control_type": "text",
    "label": "answer_layout",
    "type": "string",
    "name": "answer_layout",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "answer_layout"
    },
    "hint": "Optional. blocks (the default) or card. blocks: the new look's answer is posted as plain message blocks, with no coloured bar down its side, so it reads like a normal reply. An answer too long for that, or one Slack rejects, is posted as the card instead. card: every answer is the card, as before. The old look always uses cards. Needed on the reply call."
  },
  {
    "control_type": "text",
    "label": "genie_name",
    "type": "string",
    "name": "genie_name",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_name"
    },
    "hint": "reply: ask's genie_name output. Shown on the answer card and, if escalated, in the messages sent to the project owners."
  },
  {
    "control_type": "text",
    "label": "persona",
    "type": "string",
    "name": "persona",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "persona"
    },
    "hint": "reply: ask's persona output. Picks the answer card's colour, and is saved on the conversation row."
  },
  {
    "control_type": "text",
    "label": "keyword",
    "type": "string",
    "name": "keyword",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "keyword"
    },
    "hint": "Reply uses the ask step's keyword to save the conversation and find project owners. On ask, you may map a keyword that the trigger already recognizes. If that keyword appears in the message while the genie registry is unavailable, the responder can still post a maintenance reply."
  },
  {
    "control_type": "text",
    "label": "conversation_id",
    "type": "string",
    "name": "conversation_id",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "conversation_id"
    },
    "hint": "reply: \"Assign task to genie\"'s own conversation_id output (not ask's). Saved against the thread, so the next question in it continues the same conversation."
  },
  {
    "control_type": "text",
    "label": "thinking_ts",
    "type": "string",
    "name": "thinking_ts",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thinking_ts"
    },
    "hint": "reply: ask's thinking_ts output (the ts of the \"<genie> is thinking...\" message). The first message of the reply edits this one into the answer; blank posts a fresh message instead."
  },
  {
    "control_type": "text",
    "label": "reply_thread_ts",
    "type": "string",
    "name": "reply_thread_ts",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "reply_thread_ts"
    },
    "hint": "reply: the thread to post the reply in and save the conversation against. Map ask's channel / thread_ts outputs, or leave blank to fall back to thread_ts then message_ts."
  },
  {
    "control_type": "text",
    "label": "genie_response",
    "type": "string",
    "name": "genie_response",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_response"
    },
    "hint": "reply and review_prepare: full answer text from Assign task to genie. review_advance: JSON returned by the fresh review call."
  },
  {
    "control_type": "text",
    "label": "genie_error",
    "type": "string",
    "name": "genie_error",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_error"
    },
    "hint": "Map the error message from the Workato On error branch for \"Assign task to genie\". Call the responder with action = reply and the normal ask outputs, including channel, reply_thread_ts and thinking_ts. The responder posts a maintenance message in the thread and sends the redacted error to the developer by DM."
  },
  {
    "control_type": "text",
    "label": "question",
    "type": "string",
    "name": "question",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "question"
    },
    "hint": "The question output from ask. Used for review and for project owner escalation on reply."
  },
  {
    "control_type": "text",
    "label": "task_instructions",
    "type": "string",
    "name": "task_instructions",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "task_instructions"
    },
    "hint": "review_prepare and review_advance: original task instructions returned by ask."
  },
  {
    "control_type": "text",
    "label": "projects_json",
    "type": "string",
    "name": "projects_json",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "projects_json"
    },
    "hint": "review_advance: configured projects returned by ask. Used to check the data table scope."
  },
  {
    "control_type": "text",
    "label": "data_tables_json",
    "type": "string",
    "name": "data_tables_json",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "data_tables_json"
    },
    "hint": "review_advance: configured data tables returned by ask."
  },
  {
    "control_type": "text",
    "label": "review_state_json",
    "type": "string",
    "name": "review_state_json",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "review_state_json"
    },
    "hint": "review_advance: review state returned by review_prepare or the last review_advance call."
  },
  {
    "control_type": "text",
    "label": "detect_unanswered",
    "type": "string",
    "name": "detect_unanswered",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "detect_unanswered"
    },
    "hint": "Optional. auto (the default) or marker. auto: an answer that reads like \"I don't have that information\" counts as unanswered even with no [[NEEDS_HUMAN]] marker (checked on the first 350 characters of an answer under 800). marker: the old behaviour -- only the marker, a failure or an empty answer count. Needed on the reply call."
  },
  {
    "control_type": "text",
    "label": "owner_ping",
    "type": "string",
    "name": "owner_ping",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "owner_ping"
    },
    "hint": "Optional. once (the default) or always. once: the project owners are brought in only the first time a thread goes unanswered; a later unanswered question in the same thread posts no tag and sends no DM. always: the old behaviour, an escalation on every unanswered question. A blocked refusal's DM is sent every time regardless. Needed on the reply call."
  },
  {
    "control_type": "text",
    "label": "owner_lookup",
    "type": "string",
    "name": "owner_lookup",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "owner_lookup"
    },
    "hint": "Optional. live (the default) or stored. live: a genie whose projects have no owner stored is looked up now (the author of a recent recipe version from an @coursera.org address) and saved on the row. stored: the old behaviour, read what is saved, never look. Needed on the reply call, together with workato_api_token."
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
    "hint": "Optional. on (the default; blank = on) or off. on: the hello message (the genie's keyword on its own) lists 2-3 questions under each project, in italic: the ones Integra wrote when the genie was set up (stored on the project), else plain ones made from the project's name. off: the plain project list."
  },
  {
    "control_type": "text",
    "label": "last_editor",
    "type": "string",
    "name": "last_editor",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "last_editor"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: when the owners are brought in, the person who last changed the project (counting down from the current version of its recently updated recipes until an @coursera.org author is found) is also named as someone who may know, unless they are the owner or the asker. off: the owner only. Needed on the reply call, together with workato_api_token."
  },
  {
    "control_type": "text",
    "label": "self_ping",
    "type": "string",
    "name": "self_ping",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "self_ping"
    },
    "hint": "Optional. skip (the default; blank = skip) or ping. skip: an owner who asks something the genie can't answer is not tagged or messaged about their own question (they are told who else changed the project, once). ping: as before."
  },
  {
    "control_type": "text",
    "label": "thread_role",
    "type": "string",
    "name": "thread_role",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thread_role"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: when someone starts a conversation by typing a genie's keyword, their job title is read from their Slack profile (by Slack ID; needs users:read), kept on the thread's conversation row (forge_state.thread_role, no email), and sent to the genie with every question in that thread, whoever writes it, so the answers are written for that person's job. A thread started before this, or by someone Slack cannot look up or who has no title, stays as it was. off: the old behaviour, nothing is looked up or kept. Direct messages and mentions (direct_genie_handle): on looks up every asker's job title, keeps it on a person row of the table and answers for that job (technical, business or leader)."
  },
  {
    "control_type": "text",
    "label": "fallback_team",
    "type": "string",
    "name": "fallback_team",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "fallback_team"
    },
    "hint": "Optional. Who the \"couldn't find a project owner\" message points to, when there is truly nobody to tag: a Slack user group ID (S0123ABCD), its handle (needs usergroups:read), a ready <!subteam^ID> mention, or plain text. Blank = \"the IT Integrations team\" as plain words. Needed on the reply call."
  },
  {
    "control_type": "text",
    "label": "payload",
    "type": "string",
    "name": "payload",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "payload"
    },
    "hint": "feedback: the Slack block_actions payload from the Good / Bad response click. Map it as a formula with .to_json, or leave the raw payload= form body as sent. Read instead of user_id / channel / message_ts / thread_ts / feedback_value when those are not mapped."
  },
  {
    "control_type": "text",
    "label": "feedback_value",
    "type": "string",
    "name": "feedback_value",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "feedback_value"
    },
    "hint": "feedback: only needed when payload is not mapped. positive or negative, from the clicked button's value."
  },
  {
    "control_type": "text",
    "label": "udemy_api_key",
    "type": "string",
    "name": "udemy_api_key",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_api_key"
    },
    "hint": "Optional. Direct mode: the api-token of Udemy's Integra API endpoint (project property udemy_api_key). Blank = no Udemy question and no routing. Needed on both the ask and reply calls."
  },
  {
    "control_type": "text",
    "label": "udemy_api_url",
    "type": "string",
    "name": "udemy_api_url",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_api_url"
    },
    "hint": "Optional. Udemy's endpoint. Blank = the built-in one."
  },
  {
    "control_type": "text",
    "label": "udemy",
    "type": "string",
    "name": "udemy",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy"
    },
    "hint": "Optional. on (the default) or off: whether direct answers offer Udemy's Workato."
  },
  {
    "control_type": "text",
    "label": "thinking_style",
    "type": "string",
    "name": "thinking_style",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thinking_style"
    },
    "hint": "Optional. context (the default: the waiting line is small grey text) or section (full size)."
  },
  {
    "control_type": "text",
    "label": "name_lists",
    "type": "string",
    "name": "name_lists",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "name_lists"
    },
    "hint": "Optional. table (the default) or box: how a long set of field names is shown."
  },
  {
    "control_type": "text",
    "label": "user_stats",
    "type": "string",
    "name": "user_stats",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "user_stats"
    },
    "hint": "Optional. on (the default) or off: keep each asker's Slack details and question count on their row."
  },
  {
    "control_type": "text",
    "label": "job_lookup",
    "type": "string",
    "name": "job_lookup",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "job_lookup"
    },
    "hint": "Optional. on (the default) or off: look up a pasted job ID and give the run to the genie."
  },
  {
    "control_type": "text",
    "label": "open_thread",
    "type": "string",
    "name": "open_thread",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "open_thread"
    },
    "hint": "Optional. on (blank = on) or off: set Slack's status once on the thread so Slack opens it for the asker, with the waiting line used as usual (no animation)."
  },
  {
    "control_type": "text",
    "label": "thread_pause",
    "type": "string",
    "name": "thread_pause",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thread_pause"
    },
    "hint": "Optional. on (blank = on) or off: a Pause Integra button under answers in channel threads, a mention wakes it, and chit-chat (thanks, lol) is not answered."
  },
  {
    "control_type": "text",
    "label": "thread_context",
    "type": "string",
    "name": "thread_context",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thread_context"
    },
    "hint": "Optional. on or off (blank = off): a mention inside a thread Integra has not answered in reads the thread first (the alert and the replies), so the error need not be pasted."
  },
  {
    "control_type": "text",
    "label": "ask_workspace",
    "type": "string",
    "name": "ask_workspace",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "ask_workspace"
    },
    "hint": "Optional. on or off (blank = off): the first question of a thread gets two buttons, Coursera and Udemy; a click starts the analysis in that workspace."
  },
  {
    "control_type": "text",
    "label": "udemy_thread_jobs",
    "type": "string",
    "name": "udemy_thread_jobs",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_thread_jobs"
    },
    "hint": "Optional. on (blank = on) or off: a Udemy thread reads its runs again with udemy_workato_key, starting from the thread's recipes."
  },
  {
    "control_type": "text",
    "label": "period_runs",
    "type": "string",
    "name": "period_runs",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "period_runs"
    },
    "hint": "Optional. on (blank = on) or off: a question with a period and a number or chart (last 5 days, last 10 runs) reads the recipe's runs of that period."
  },
  {
    "control_type": "text",
    "label": "recent_runs",
    "type": "string",
    "name": "recent_runs",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "recent_runs"
    },
    "hint": "Optional. on (blank = on) or off: a question about earlier runs (or a yes to an offer to check them) reads the recipe's newest runs, not only the run of the thread."
  },
  {
    "control_type": "text",
    "label": "udemy_workato_key",
    "type": "string",
    "name": "udemy_workato_key",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_workato_key"
    },
    "hint": "Optional. A read-only Workato API token of Udemy's workspace, so a job ID can be found there too."
  },
  {
    "control_type": "text",
    "label": "thinking_rotate",
    "type": "string",
    "name": "thinking_rotate",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "thinking_rotate"
    },
    "hint": "Optional. on (the default) or off: whether the waiting line's emoji changes. Map the same value on the animator recipe."
  },
  {
    "control_type": "text",
    "label": "recipe_search",
    "type": "string",
    "name": "recipe_search",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "recipe_search"
    },
    "hint": "Optional, direct mode, ask call. project (the default; blank = project) or old. project: the projects and every recipe are read side by side, the best three projects (by name and by matching recipes) are read with their subfolders and tables, and their recipes are raised in the ranking. old: one ranking of the whole workspace, as before 2026-12-11."
  },
  {
    "control_type": "text",
    "label": "agent_animation",
    "type": "string",
    "name": "agent_animation",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "agent_animation"
    },
    "hint": "Optional, direct mode. off (the default; blank = off) or on: Slack's own agent status (\"is thinking...\", lines turning) instead of the waiting line while the genie works. If Slack refuses it, the waiting line is used. Needs the Slack app's chat:write or assistant:write scope."
  },
  {
    "control_type": "text",
    "label": "system_icons",
    "type": "string",
    "name": "system_icons",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "system_icons"
    },
    "hint": "Optional. line (the default; blank = line) or top. line: no row of system logos at the top of an answer; a system's logo (Salesforce, NetSuite :netsuite3:, Amazon S3 :s3:, Databricks...) is in front of the first sentence that names it. top: the old row of logos under the title. Reply call."
  },
  {
    "control_type": "text",
    "label": "udemy_mode",
    "type": "string",
    "name": "udemy_mode",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_mode"
    },
    "hint": "Optional. get (the default; blank = get) or post. post: a question for Udemy goes by POST to the request endpoint (no limit on its size), which writes a row in Udemy's Integra data table and runs a worker. By default (see udemy_post_wait) the POST waits for the answer in its own response; if that takes longer than a step can wait, the row is read every 5 seconds, and past that udemy_pending is true and the recipe runs the step again. Needs udemy_api_key and udemy_workato_key. get: the old GET endpoint. Ask call."
  },
  {
    "control_type": "text",
    "label": "udemy_post_url",
    "type": "string",
    "name": "udemy_post_url",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_post_url"
    },
    "hint": "Optional. The POST request endpoint of Udemy's API collection. Blank = the built-in default (.../integra-v1/integra-pst-v1). Ask call."
  },
  {
    "control_type": "text",
    "label": "udemy_table_id",
    "type": "string",
    "name": "udemy_table_id",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_table_id"
    },
    "hint": "Optional. The UUID of Udemy's Integra data table, which the request rows are read from. Blank = the built-in default. Ask call."
  },
  {
    "control_type": "text",
    "label": "udemy_post_wait",
    "type": "string",
    "name": "udemy_post_wait",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_post_wait"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: with udemy_mode = post, the POST waits for Udemy's answer in its own response (about a minute), so a quick question needs no reading of the row. off: the POST answers at once and the row is read every 5 seconds. Ask call."
  },
  {
    "control_type": "text",
    "label": "udemy_purge",
    "type": "string",
    "name": "udemy_purge",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "udemy_purge"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: with udemy_mode = post, Udemy's request row is deleted (through the endpoint) once the answer is in Slack. off: the row stays (Udemy's daily purge removes it later). Ask call."
  },
  {
    "control_type": "text",
    "label": "jira_button",
    "type": "string",
    "name": "jira_button",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_button"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: a Create Jira button under an answer that analyses an issue, problem or bug, and \"create jira ...\" typed to Integra prepares a ticket (jira_run and the jira_* outputs). off: no button, and the typed words go to the genie as before. Ask, reply and click calls."
  },
  {
    "control_type": "text",
    "label": "jira_key",
    "type": "string",
    "name": "jira_key",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_key"
    },
    "hint": "jira_done call: the key of the Jira ticket the function recipe made (for example DI-335). Leave blank when it failed."
  },
  {
    "control_type": "text",
    "label": "jira_error",
    "type": "string",
    "name": "jira_error",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_error"
    },
    "hint": "jira_done call: why the Jira ticket could not be made. Leave blank when it was made."
  },
  {
    "control_type": "text-area",
    "label": "jira_context",
    "type": "string",
    "name": "jira_context",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_context"
    },
    "hint": "jira_done call: the jira_context this step returned with jira_run (channel, thread, the status line, the person), passed back unchanged by the function recipe."
  },
  {
    "control_type": "text",
    "label": "jira_user_ids",
    "type": "string",
    "name": "jira_user_ids",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_user_ids"
    },
    "hint": "Optional. Slack member IDs (like U029BCDA22K), separated by commas or spaces: only they may create a Jira ticket through Integra (the Create Jira button is put under their answers only; a click or a typed create jira from anyone else is refused). Blank = anyone. A value with no valid ID allows nobody. Ask and click calls."
  },
  {
    "control_type": "text-area",
    "label": "jira_ai_response",
    "type": "string",
    "name": "jira_ai_response",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_ai_response"
    },
    "hint": "jira_write call: the genie's answer (the ticket as a JSON object: summary, description in Jira wiki markup, business_value, severity, labels). Blank = the plain draft."
  },
  {
    "control_type": "text",
    "label": "jira_title",
    "type": "string",
    "name": "jira_title",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_title"
    },
    "hint": "jira_done call: the ticket's final summary, shown under its link."
  },
  {
    "control_type": "text",
    "label": "jira_ai",
    "type": "string",
    "name": "jira_ai",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "jira_ai"
    },
    "hint": "Optional. on (the default; blank = on) or off. on: the Create Jira click builds a task for the Integra Jira Writer genie (jira_ai_task); off: no task, so the ticket is the plain draft. Ask and click calls."
  },
  {
    "control_type": "text",
    "label": "genie_kind",
    "type": "string",
    "name": "genie_kind",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_kind"
    },
    "hint": "reply call: the genie's topic_kind (structured output): issue, explain, howto, lookup or chat. Used only when genie_signals is on."
  },
  {
    "control_type": "text",
    "label": "genie_ticket",
    "type": "string",
    "name": "genie_ticket",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_ticket"
    },
    "hint": "reply call: the genie's needs_ticket (structured output): yes or no. yes = the message is about something broken that a person must fix, so the answer gets the Create Jira button. Used only when genie_signals is on."
  },
  {
    "control_type": "text",
    "label": "genie_asks",
    "type": "string",
    "name": "genie_asks",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_asks"
    },
    "hint": "reply call: the genie's asks_back (structured output): yes if the answer is a question back to the person. Used only when genie_signals is on."
  },
  {
    "control_type": "text",
    "label": "genie_signals",
    "type": "string",
    "name": "genie_signals",
    "optional": true,
    "extends_schema": false,
    "details": {
      "real_name": "genie_signals"
    },
    "hint": "Optional. on = use genie_kind, genie_ticket and genie_asks (the genie's own reading of the message) to decide the Create Jira button and whether the answer is a clarifying question; blank or off = ignore them, the word rules decide (the default). Ask and reply calls."
  }
]
