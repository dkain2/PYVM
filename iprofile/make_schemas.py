"""
make_schemas.py -- writes iprofile_input_schema.json and iprofile_output_schema.json beside iprofile.py.

    python3 make_schemas.py

The input fields are listed here (text fields only: the step is called from other recipes, so no
pick lists). The output fields come from MODAL_OUTPUT in iprofile.py, so a new output key cannot be
forgotten; the monthly DM's few summary fields are added by hand. test_iprofile.py fails if a
file here and the step disagree.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# name, label, hint, control_type
INPUTS = [
    ("payload", "Event", "The whole Slack event, as the trigger's .to_json: the Slack Click recipe passes the button "
                         "or dropdown event, the Main recipe passes the slash command's context. Any shape is read.",
     "text-area"),
    ("workato_dev_api", "Workato API token", "Reads the activity data table. Map the project property.", "text"),
    ("slack_bot_token", "Slack bot token", "The Workbot app's bot token: views.open, views.update, users.info. "
                                           "Blank = no Slack calls (the view comes back in view_json).", "text"),
    ("look", "Look", "new or old. Blank is new. old is the long single window, exactly as before.", "text"),
    ("loading", "Loading card", "on, all or off. Blank is on: a 'getting your numbers' card while a new window "
                                "opens. all also shows it on every click; off never.", "text"),
    ("picker", "Dropdown", "on or off. Blank is off. on adds a 'Jump to...' dropdown. Needs a click recipe "
                           "listening to block_actions:static_select (see README).", "text"),
    ("features", "Extra features", "Free text. chart = a bar chart of recent sessions on an activity's page "
                                   "(off by default; tried first, dropped if Slack refuses it).", "text"),
    ("dry_run", "Dry run", "on = no Slack calls; the page comes back in view_json. Blank is off.", "text"),
    ("activity", "Start page", "For a test run without an event: home, badges or an activity name. Blank is home.",
     "text"),
    ("user_id", "Slack user id", "For a test run without an event.", "text"),
    ("trigger_id", "Trigger id", "For a test run without an event.", "text"),
    ("view_id", "View id", "For a test run: update this window instead of opening one.", "text"),
    ("user_image_url", "Photo URL", "Override the photo from users.info.", "text"),
    ("tz_offset", "Timezone offset", "Seconds east of UTC; override what users.info says.", "text"),
    ("activity_image_urls", "Activity banners", "JSON object keyed by activity; '' turns a banner off.", "text-area"),
    ("mode", "Mode", "Blank = the interactive profile. monthly = the monthly DM (unchanged).", "text"),
    ("slack_token", "Monthly DM bot token", "Monthly mode only.", "text"),
    ("month", "Month", "Monthly mode only: YYYY-MM. Blank is last month.", "text"),
    ("channel_id", "Channel id", "Monthly mode only.", "text"),
]

MONTHLY_OUTPUT = [
    ("month", "string"), ("month_label", "string"), ("month_start", "string"), ("month_end", "string"),
    ("test_mode", "boolean"), ("candidates", "integer"), ("attempted", "integer"), ("sent", "integer"),
    ("skipped", "integer"), ("failed", "integer"),
]


def kind(value):
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, list):
        return "array"
    return "string"


def output_fields():
    try:                                   # Workato has `requests`; a bare machine may not
        import requests  # noqa: F401
    except ImportError:
        import types
        sys.modules["requests"] = types.ModuleType("requests")
    import iprofile
    fields = []
    for name, value in iprofile.MODAL_OUTPUT.items():
        field = {"name": name, "label": name.replace("_", " ").capitalize(), "type": kind(value), "optional": True}
        if field["type"] == "array":
            field["of"] = "string"
        fields.append(field)
    for name, typ in MONTHLY_OUTPUT:
        fields.append({"name": name, "label": name.replace("_", " ").capitalize(), "type": typ, "optional": True})
    fields.append({"name": "errors", "label": "Errors", "type": "array", "of": "string", "optional": True})
    fields.append({"name": "results", "label": "Results", "type": "array", "of": "object", "optional": True,
                   "properties": [{"name": n, "label": n.replace("_", " ").capitalize(), "type": t, "optional": True}
                                  for n, t in (("user_id", "string"), ("name", "string"), ("ok", "boolean"),
                                               ("sent", "boolean"), ("error", "string"),
                                               ("skipped_reason", "string"))]})
    return fields


def input_fields():
    return [{"control_type": control, "label": label, "name": name, "type": "string", "optional": True,
             "hint": hint} for name, label, hint, control in INPUTS]


if __name__ == "__main__":
    with open(os.path.join(HERE, "iprofile_input_schema.json"), "w") as handle:
        json.dump(input_fields(), handle, indent=1)
    with open(os.path.join(HERE, "iprofile_output_schema.json"), "w") as handle:
        json.dump(output_fields(), handle, indent=1)
    print("wrote iprofile_input_schema.json ({} fields) and iprofile_output_schema.json ({} fields)".format(
        len(INPUTS), len(output_fields())))
