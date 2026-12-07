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
