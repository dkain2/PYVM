# iProfile 2.0

`/iprofile` and the **View my profile** button under a badge post, rebuilt as the 3-recipe pattern.
One Python step does everything; the two recipes in front of it only pass the Slack event on.

| Recipe (dev, folder 35780838) | Id | Does |
|---|---|---|
| iProfile - Function | 84423290 | The only copy of [iprofile.py](iprofile.py). Reads the table, builds the pages, calls Slack (`views.open`, `views.update`, `users.info`). Tokens mapped here: `workato_dev_api` ← `dev_workato_api_key_dheeraj`, `slack_bot_token` ← `slackbot-key`. |
| iProfile - Main | 76478328 | The `/iprofile` slash command (Workbot `plank channel profile`). It is the OLD Iprofile recipe with a new body: a Workbot command belongs to the recipe that defined it, so a second recipe with the same command is never sent it. Its trigger is unchanged; its steps now just call the function with the command's `context` (.to_json). Version 38 is the old code (Workato version history, or [recipe_76478328_raw.json](live_2026-12-17/recipe_76478328_raw.json)). |
| iProfile - Slack Click | 84423300 | Every button whose action_id starts with `iprofile_`: the badge-post button **and** every button inside the profile. Passes the whole event (.to_json). |

Live since 2026-12-17. Left over and stopped: 84423296 (my first, duplicate Main: never received the command; safe to delete) and the old button recipe 82971236 (rollback).

## What people see

1. `/iprofile` opens a small "Getting your numbers..." card at once (Slack's `trigger_id` lives 3 seconds), then the **overview**:
   who they are, up to six highlights (live streak, team records, going since, badges, golden days, open challenges,
   a banked streak freeze), **Next up** (nearest badges and the nearest round number, with progress bars), one short card
   per recently active activity with a **Details** button, the quiet ones as small buttons, and **Badges** / **Refresh**.
2. **Details** swaps the same window to that activity: streak state, recent sessions, stats with ranks, **tier** and
   **next milestone** (bars), team records. Overview / ‹ Prev / Next › / Refresh walk around.
3. **Badges** is its own page: everything earned, the latest, and what is nearest.

`/iprofile plank` or `/iprofile badges` opens that page first.

## Read the way spotter writes it

[spotter.py](../spotter/spotter.py) is the only writer of these rows, so the profile follows it:

* units, names, tier ladders and milestone ladders are spotter's (copied; a test fails if they drift: `SPOT`, `PERSONAL_MARKS`);
  every timed activity now reads as a duration (a 45-minute run is `45m`, not `45`);
* a streak is **alive** by spotter's working-day rule (`business_day_gap`, copied): Friday's log is still a live streak on
  Monday, weekends never break one, a banked freeze covers one missed working day. The old profile counted calendar days and
  called Friday's streak "lapsed" on Monday;
* `freeze_credits` and `golden_dates` are read for the highlights; the badge engine is identical to spotter's (tested).

## Switches (text inputs on the function's Python step; blank = default)

| Input | Values | Effect |
|---|---|---|
| `look` | new / **old** | old = the long single modal, exactly as before (same data, opened the new way) |
| `loading` | **on** / all / off | the "getting your numbers" card: on = when a window opens, all = also on every click, off = never |
| `picker` | on / **off** | a "Jump to..." dropdown (top right of an activity page, under the name on the overview) |
| `features` | `chart` | Slack's bar-chart block on an activity page; tried first, dropped if Slack refuses it |
| `activity_image_urls` | JSON | banners, as before |

`picker` needs one more recipe: copy iProfile - Slack Click, set the trigger's event name to the custom value
`block_actions:static_select` (the trigger lets you type one), same condition, same call. Not built; the step already reads the pick.

## Go live (swap, at a quiet moment)

Done 2026-12-17 (Function 84423290 and Slack Click 84423300 running; Main is 76478328 with its new body; old button recipe 82971236 stopped).
Try `/iprofile`, Details, Prev/Next, Badges, Refresh, and the button under a badge post.

Back out: restore version 38 of 76478328 in Workato (its history), stop 84423290 and 84423300, start 82971236.

## Not verified live yet

* The first real click inside the window (Workbot does deliver in-window clicks with `container.view_id`: seen on the DiceUp home tab).
* Photo and timezone need `users:read` on `slackbot-key`; without it the profile still opens (no photo, UTC dates).
* Threads inside the Python step (the reads run side by side; if threads are refused they run one after another).

## Files

* [iprofile.py](iprofile.py): the step. Old code kept as it was; version 2 is the "VERSION 2" section.
* [iprofile_input_schema.json](iprofile_input_schema.json), [iprofile_output_schema.json](iprofile_output_schema.json): written by [make_schemas.py](make_schemas.py).
* [test_iprofile.py](test_iprofile.py): `python3 -B -m unittest test_iprofile` (74 tests, no network).
* [preview/](preview/): `python3 render_preview.py` draws the pages from your real numbers (others' names hidden); [profile_preview.png](preview/profile_preview.png) is the last run; `view_*.json` can be pasted into Block Kit Builder.
* [live_2026-12-17/](live_2026-12-17/): the code and both recipes as they were (rollback record; the test compares against this code).

Push new code to the function only: `cd ../workato_patterns/three_recipe && python3 build_three_recipes.py --name "iProfile" --code ../../iprofile/iprofile.py --inputs ../../iprofile/iprofile_input_schema.json --outputs ../../iprofile/iprofile_output_schema.json --push-code`

Monthly DM (`mode` = monthly) is carried over; its header crashed in the live code (`'str' object is not callable`: a parameter called `label` hid the `label()` function) and is fixed here. The stopped recipe "Monthly Iprofile Update" (81856564) still holds its own old copy.
