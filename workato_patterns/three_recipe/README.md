# The 3-recipe pattern

One Python step, one place to change it, two ways in.

| Recipe | Trigger | Body |
|---|---|---|
| **&lt;Name&gt; - Function** | Recipe function, one optional input `payload` | try → the Python step (masked) → catch → Notify Via Email - Callable v2 (44908641) |
| **&lt;Name&gt; - SCH** | Scheduler, daily at a time in a timezone | try → call the function with **nothing** → catch → 44908641 |
| **&lt;Name&gt; - Slack Click** | Workbot "New event" `block_actions:button`, condition: `action_id` starts with `<prefix>` | try → call the function with **payload = the whole trigger output (.to_json)** → catch → 44908641 |

- **With a slash command** (`--command /name`, `--no-sch`): a fourth shape, `<Name> - Main`, a Workbot slash command whose
  `context` (who, the text after it, trigger_id) goes to the function as `payload`. The pattern then reads "one function, one
  slash command, one click recipe" (first use: iProfile, ids in `iprofile.ids.json`). `--command-domain/-name/-scope` set the
  Workbot command words (defaults `plank channel profile`, the live /iprofile's).
- **A Workbot command belongs to the recipe that defined it** (found 2026-12-17): a second recipe with the same App / Action / Data words and slash command is never sent the command, even when the first is stopped. So when a slash command already exists, do not build a new Main: `--adopt-main <recipe id>` keeps that recipe's trigger and replaces its steps with the call to the function (rollback: its version history).
- The Python decides for itself: a payload means a Slack click, no payload means the scheduled run. Its button
  `action_id`s all start with the same prefix, so the click recipe's condition lets exactly those through.
- The code and the token mappings live **only in the function**. A code change is one push to the function.
- Every action step is masked (they carry tokens or the Slack event).
- All three are created **stopped**. Map the tokens in the function, start the **function first** (a stopped
  function makes the callers fail with "Can't call a stopped recipe"), then the other two.
- A Python step written for this pattern follows `recipe_stopper/recipe_stopper.py`: `mode` (blank = automatic),
  `payload` (any shape: object, JSON, the `{"block_actions:button": {...}}` wrapper), text inputs only, a test file
  beside it, `--write-schemas` for the two schema files.
- Button handler recipes should get a "never" rule in the Recipe Stopper (Workato Ops Records,
  `recipe_stop_rule:dev:<id>`): they only run when someone clicks, so idle days say nothing.

## Build

```bash
cd workato_patterns/three_recipe
python3 build_three_recipes.py --name "My Thing" --folder <folder id> \
    --code ../../my_thing/my_thing.py \
    --inputs ../../my_thing/my_thing_input_schema.json \
    --outputs ../../my_thing/my_thing_output_schema.json \
    --prefix my_thing_ --time 13:00 --tz Asia/Kolkata --map '{"dry_run": "no"}'      # dry run
# add --apply to create; ids are kept in my_thing.ids.json
python3 build_three_recipes.py --name "My Thing" --code ... --inputs ... --outputs ... --push-code   # later changes
```

`--no-sch` / `--no-click` leave a part out. `--command /name` adds the Main recipe (see above). `--map` can carry project-property pills for the tokens, e.g. `{"slack_bot_token": "#{_dp('{\"pill_type\":\"project_property\",\"property_name\":\"slackbot-key\"}')}"}`. Token: `WORKATO_API_TOKEN` (environment or `~/.zshrc`), dev workspace.

## Files

- `build_three_recipes.py`: the builder (dry run by default).
- `templates.json`: step shapes copied from working dev recipes (Workbot trigger from 83980480, scheduler + catch +
  error call from 73183348, Python step schema wrappers from 47138429). No tokens.
- `recipe_stopper.ids.json`: the first use. Function 84227075, SCH 84225429, Slack Click 84225428.

## Gotchas this handles

- `POST /api/recipes` wants `folder_id` as a string.
- Step mappings are dropped on create, and also unless the step carries `extended_input_schema` (Python step:
  the form-schema-builder wrapper; call step: a "Parameters" object). So the builder puts the schemas in and
  `PUT`s the tree again after creating it.
- A running recipe cannot be changed: the builder stops it, updates it and starts it again.
- The error call's datapills point at the catch step, so they are rewritten to the new catch's id.
