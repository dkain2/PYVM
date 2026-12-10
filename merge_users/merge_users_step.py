"""Merge old Slack ids into new ones -- a Workato Python step.   GENERATED: do not edit.

Built by build_merge_step.py from spotter/spotter.py and merge_users/merge_users.py. To change it,
change those and run the build again, then paste this whole file into the step.

Inputs (all text; see merge_users_input_schema.json)
    workato_key   API token that can read and write the data table (masked)
    slack_token   Slack token with users:read (masked) -- or paste members_json instead
    channel       the channel whose members are the current ones, and whose rows are used
    apply         yes to write; anything else is a dry run
    only          one person's name, to try it on one person first
    undo_json     the undo_json of an earlier run: puts that run back
    time_budget   seconds per run, 20-80 (default 65; a Workato step is stopped at 90)
A run that is out of time stops cleanly between steps; run it again with the same inputs.
"""
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

# ==========================================================================
# From spotter/spotter.py (50 pieces)
# ==========================================================================

TABLE_ID = "0b863cb1-4712-416b-a9d5-7bf7f2f9b059"


TABLE_QUERY_URL = "https://data-tables.workato.com/api/v1/tables/{}/query".format(TABLE_ID)


TABLE_RECORDS_URL = "https://data-tables.workato.com/api/v1/tables/{}/records".format(TABLE_ID)


TABLE_RECORD_URL = TABLE_RECORDS_URL + "/{}"


HTTP_TIMEOUT = 30


GOLDEN_TS_CUTOFF = 6


GOLDEN_COOLDOWN_DAYS = 7


STREAK_MILESTONES = (7, 14, 21, 30, 50, 100)


HEATMAP_KEEP_DAYS = 371


TOTAL_COLUMNS = ("total", "plank_photo", "current_weight", "current_fat", "current_muscle")


COLUMN_CHUNK = 9500


TOTAL_CAPACITY = COLUMN_CHUNK * len(TOTAL_COLUMNS)


COLUMNS = {
    "record_key": "81f48f77-2849-428a-b84d-1f11ff301b83",
    "row_type": "61b928b9-46b7-430c-a40f-873b187591e2",
    "id": "3edd5f8c-137d-46fd-966e-b067f2772838",
    "name": "aa7e6bf6-4cf7-4830-bade-38a1ccc710cd",
    "current_value": "20b624b5-587c-4a2e-aa43-bdb8e21a5fe9",
    "plank_duration": "7c46ae93-c5a9-410a-bd1d-27d4dbec30e5",
    "total": "e96b5acc-4196-497e-a18b-7faf7016ec4c",
    "direct_grant_count": "fb1a16ae-de15-4a5b-9772-cdd7ea78809b",
    "max_of_this_set": "9d21ef32-b766-4d83-a747-efda4ebe4102",
    "personal_best_single_set": "6198fe02-e888-44a8-bd01-b47d75ee896d",
    "total_planks": "ea80e176-5bfb-421d-bafe-dd4828d67916",
    "heatmap_dates": "7f8871d1-1613-4faa-94e6-a7ef3649cc25",
    "plank_tier": "b346d073-149f-43c1-b38e-58c14c6358e8",
    "first_seen": "0e8058db-6de1-4bae-98eb-4e45fc506435",
    "current_streak": "4d1c875f-fa4d-474d-9610-82e07f0a98b6",
    "updated_at": "387a94cf-91df-43ca-a341-b574de95ac9d",
    "longest_streak": "f7da78dd-d5db-4e94-befa-7fc5c3ffc1dc",
    "daily_post_count": "cea486f4-455c-4fd0-b2a2-6e1a6618b751",
    "leaderboard_optout": "101f8dcb-f067-4045-af61-0799494651b8",
    "freeze_credits": "05190c05-4687-4ea2-9cbe-38985296ff20",
    "week_count": "78f82863-cd14-470b-9df7-15e4b9c2de95",
    "last_processed_ts": "5761a90c-832e-4bf5-aaee-5d6a4d43f045",
    "golden_dates": "b9517b86-4175-4d78-80b1-dfbf832f803c",
    "plank_photo": "f801caa5-b3c2-4f07-a98c-7b2d24c66689",
    "current_weight": "08ec0542-79af-43a9-8d58-de30e14a6c51",
    "current_fat": "ce9c49a6-c1f9-4169-8833-a3721d6c38b5",
    "current_muscle": "ac156767-3d8e-42d1-bcd9-b78ca84b6d51",
    "last_golden_date": "1dca704b-ecff-4935-9a9c-dc12151ed0e1",
    "is_private": "5b646ace-6026-4395-ae8e-1cb513b1e9b8",
    # events (see the events section): which event a row belongs to, and for which activity
    "group_id": "4c96f075-78db-41ac-bfc2-6ac195b8df2c",
    "grant_type": "355e769f-0aa3-46be-bea3-5c2b3442f658",
    # the poster's email, kept on every row they log (see SAVE_EMAIL_MODES)
    "email": "48b91349-87ee-40ab-ae0f-93c3810ac166",
    # weekly challenges (see the weekly challenge section): where an accepted goal is kept
    "content": "3c42b96c-a909-423b-8545-f438366b5702",
}


COLUMN_TYPES = {
    "record_key": "string",
    "row_type": "string",
    "id": "string",
    "name": "string",
    "current_value": "string",
    "plank_duration": "integer",
    "total": "string",
    "direct_grant_count": "integer",
    "max_of_this_set": "integer",
    "personal_best_single_set": "integer",
    "total_planks": "integer",
    "heatmap_dates": "string",
    "plank_tier": "string",
    "first_seen": "date",
    "current_streak": "integer",
    "updated_at": "date",
    "longest_streak": "integer",
    "daily_post_count": "integer",
    "leaderboard_optout": "boolean",
    "freeze_credits": "integer",
    "week_count": "integer",
    "last_processed_ts": "string",
    "golden_dates": "string",
    "plank_photo": "string",
    "current_weight": "string",
    "current_fat": "string",
    "current_muscle": "string",
    "last_golden_date": "date",
    "is_private": "boolean",
    "group_id": "string",
    "grant_type": "string",
    "email": "string",
    "content": "string",
}


ACTIVITIES = {
    "IPUSHUP": {
        "name": 'Pushup',
        "unit_singular": 'rep',
        "unit_plural": 'reps',
        "row_type": 'pushup_users',
        "synonyms": 'pushup, push up, push-up, press up, press-up, pushups',
        "family": 'strength',
        "tone": (  # skill
            'High-energy, punchy, explosive. Energy scales with rep count — small sets '
            'get warm encouragement, big sets get full "ELITE, I need to sit down" hype. '
            'PR/tier language welcome when the data supports it. Every rep count gets '
            'full respect regardless of magnitude; 5 reps and 50 reps are both wins. '
        ),
        "tiers": [  # 10 rungs, highest first
            (5000, 'The Floor Fears You'),
            (3000, 'Obsidian Force'),
            (1500, 'The Feared'),
            (1000, 'The Unbroken'),
            (500, 'Chest of Steel'),
            (250, 'Steel Nerve'),
            (100, 'Iron Will'),
            (50, 'Ground Punisher'),
            (20, 'Building Force'),
            (1, 'First Push'),
        ],
    },
    "IPULLUP": {
        "name": 'Pullup',
        "unit_singular": 'rep',
        "unit_plural": 'reps',
        "row_type": 'pullup_users',
        "synonyms": 'pullup, pull up, pull-up, chin up, chinup',
        "family": 'strength',
        "tone": (  # skill
            'Check the input message again for words like ipullup, iswam,ipushup and '
            "call 'Activity & Tone Decider' Activity again "
        ),
        "tiers": [  # 10 rungs, highest first
            (1000, 'Gravity'),
            (750, 'Titan of the Bar'),
            (500, 'The Immovable'),
            (300, 'The Relentless'),
            (150, 'Bar Conqueror'),
            (75, 'Steel Grip'),
            (40, 'Iron Grip'),
            (20, 'Rising Force'),
            (5, 'Hang Tough'),
            (1, 'First Pull'),
        ],
    },
    "ISQUAT": {
        "name": 'Squat',
        "unit_singular": 'rep',
        "unit_plural": 'reps',
        "row_type": 'squat_users',
        "synonyms": 'squat, squats, air squat',
        "family": 'strength',
        "tone": (  # added
            'High-energy, punchy. Same performance family as pushups and pullups. PR and '
            'tier language welcome when the data supports it. 15 reps from someone '
            'starting out gets the same energy as 100 from a regular. '
        ),
        "tiers": [  # 10 rungs, highest first
            (3000, 'Earthquake'),
            (2000, 'Obsidian Stance'),
            (1500, 'Foundation Breaker'),
            (750, 'The Unshaken'),
            (400, 'Steel Quads'),
            (200, 'Iron Legs'),
            (100, 'Deep Dropper'),
            (50, 'Low & Loaded'),
            (15, 'Getting Low'),
            (1, 'First Drop'),
        ],
    },
    "IWORKOUT": {
        "name": 'Workout',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'workout_users',
        "synonyms": ('workout, worked out, working out, gym, gym session, lifting, weights, '
                     'training, pilates, bootcamp, boot camp, bootcamped'),
        "family": 'strength',
        "tone": (  # added
            'Energetic and encouraging without demanding detail -- this is the catch-all '
            'for a session that was not one single movement. Celebrate the minutes put '
            'in, never the exercises chosen or the weight moved. A 15-minute session '
            'gets the same respect as 90. '
        ),
        "tiers": [  # 10 rungs, highest first -- minutes
            (20000, 'Iron Immortal'),
            (10000, 'Training Legend'),
            (5000, 'The Relentless'),
            (2500, 'Forged in Reps'),
            (1500, 'Session Machine'),
            (500, 'Gym Regular'),
            (200, 'Building the Habit'),
            (100, 'Warmed Up'),
            (30, 'Getting Going'),
            (10, 'First Session'),
        ],
    },
    "IRUN": {
        "name": 'Run',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'run_users',
        "synonyms": 'run, running, ran, jog, jogging',
        "family": 'endurance',
        "tone": (  # added
            'Steady-effort endurance framing rather than explosive. Warm and '
            'encouraging. Celebrate distance covered and consistency, never pace. A slow '
            '10 minutes counts exactly as much as a fast 40. '
        ),
        "tiers": [  # 10 rungs, highest first
            (2000, 'Eternal Runner'),
            (1000, 'Marathon Legend'),
            (500, 'Ultra Relentless'),
            (250, 'Endurance Forged'),
            (100, 'Road Warrior'),
            (50, 'Distance Eater'),
            (25, 'Steady Strider'),
            (10, 'Trail Starter'),
            (3, 'Pace Finder'),
            (1, 'First Mile'),
        ],
    },
    "ISWAM": {
        "name": 'Swim',
        "unit_singular": 'minutes',
        "unit_plural": 'minutes',
        "row_type": 'swim_users',
        "synonyms": 'swim, swimming, swam, laps , swam for 1 hours',
        "family": 'endurance',
        "tone": (  # skill
            'Energetic, achievement-forward — same performance family as '
            'pushups/pullups/running. PR and record language welcome when the data '
            'supports it. Celebrate the whole range equally: 2 laps for someone building '
            'confidence in water gets the same energy as 40 laps from a regular. If '
            'duration is logged instead of laps, treat it the same as running — '
            'steady-effort endurance framing rather than single-rep explosiveness. '
        ),
        "tiers": [  # 10 rungs, highest first
            (50000, 'Poseidon'),
            (25000, 'Ocean Sovereign'),
            (10000, 'Leviathan'),
            (5000, 'Deep Current Master'),
            (2500, 'Tide Tamer'),
            (1000, 'Wave Rider'),
            (500, 'Current Breaker'),
            (200, 'Steady Swimmer'),
            (50, 'Finding Flow'),
            (1, 'First Splash'),
        ],
    },
    "ICARDIO": {
        "name": 'Cardio',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'cardio_users',
        "synonyms": 'cardio, cardio session, hiit, treadmill, elliptical, rowing machine, skipping',
        "family": 'endurance',
        "tone": (  # added
            'Steady-effort endurance framing, warm and encouraging. Celebrate minutes '
            'spent with the heart rate up and the consistency of coming back, never '
            'intensity or pace. A gentle 10 minutes counts exactly as much as a brutal '
            '45. '
        ),
        "tiers": [  # 10 rungs, highest first -- minutes
            (20000, 'Engine Eternal'),
            (10000, 'Heartbeat Legend'),
            (5000, 'Furnace'),
            (2500, 'Endurance Forged'),
            (1500, 'Steady Engine'),
            (500, 'Cardio Regular'),
            (200, 'Finding Rhythm'),
            (100, 'Warmed Up'),
            (30, 'Heart Rate Up'),
            (10, 'First Sweat'),
        ],
    },
    "ICYCLE": {
        "name": 'Cycling',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'cycle_users',
        "synonyms": 'cycle, cycling, cycled, bike, biking, biked, bike ride, spinning',
        "family": 'endurance',
        "tone": (  # added
            'Steady-effort endurance framing, warm and a little breezy. Celebrate time '
            'in the saddle and the habit of riding, never speed, distance or gear. A '
            'slow commute counts exactly as much as a long weekend ride. '
        ),
        "tiers": [  # 10 rungs, highest first -- minutes
            (20000, 'Eternal Rider'),
            (10000, 'Peloton Legend'),
            (5000, 'Mountain Conqueror'),
            (2500, 'Endless Saddle'),
            (1500, 'Road Regular'),
            (500, 'Steady Spinner'),
            (200, 'Finding Cadence'),
            (100, 'Wheels Rolling'),
            (30, 'Warming the Legs'),
            (10, 'First Ride'),
        ],
    },
    "ISTEPS": {
        "name": 'Steps',
        "unit_singular": 'step',
        "unit_plural": 'steps',
        "row_type": 'step_users',
        "synonyms": 'steps, walking, walked, step count',
        "family": 'habit',
        "tone": (  # skill
            'Modest, non-competitive, warm. Frame around building the habit of moving '
            'more instead of sitting for long hours — kitchen to bedroom, a short errand '
            'on foot, a small outdoor stroll all count equally. Never brag-framed, even '
            'with a record in the payload; acknowledge milestones gently rather than '
            'hyping them like a pushup PR. '
        ),
        "tiers": [  # 10 rungs, highest first
            (10000000, 'Crore Crusher'),
            (5000000, 'Half-Crore Hero'),
            (2000000, 'Two Million Titan'),
            (1000000, 'Millionaire Steps'),
            (500000, 'Five Lakh Legacy'),
            (250000, 'Quarter-Million Strider'),
            (100000, 'Lakh Club'),
            (50000, 'Fifty Thousand Strong'),
            (20000, 'Step Committed'),
            (5000, 'First Thousand'),
        ],
    },
    "ISTAIRS": {
        "name": 'Stairs',
        "unit_singular": 'flight',
        "unit_plural": 'flights',
        "row_type": 'stairs_users',
        "synonyms": 'stairs, staircase, flights, stair climbing',
        "family": 'habit',
        "tone": (  # added
            'Warm and lightly playful about the everyday nature of it. Frame around '
            'choosing the stairs over the lift, not athletic achievement. Milestones '
            'acknowledged gently. '
        ),
        "tiers": [  # 10 rungs, highest first
            (20000, 'Cloud Walker'),
            (10000, 'Summit Legend'),
            (5000, 'Skyline Climber'),
            (2500, 'Tower Conqueror'),
            (1500, 'Vertical Voyager'),
            (500, 'Elevator'),
            (200, 'Floor Crusher'),
            (100, 'Stair Regular'),
            (30, 'Step Up Starter'),
            (10, 'First Flight'),
        ],
    },
    "IDANCE": {
        "name": 'Dance',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'dance_users',
        "synonyms": 'dance, dancing, danced',
        "family": 'habit',
        "tone": (  # added
            'Joyful, loose, a bit silly. This is movement for fun, not performance. '
            'Never mention technique or skill. Celebrate that they moved at all. '
        ),
        "tiers": [  # 10 rungs, highest first
            (20000, 'Dance Immortal'),
            (10000, 'Legendary Mover'),
            (5000, 'Full-Body DJ'),
            (2500, 'Rhythm Royalty'),
            (1500, 'Dance Floor Royalty'),
            (500, 'Rhythm Regular'),
            (200, 'Groove Finder'),
            (100, 'Groove Starter'),
            (30, 'Beat Curious'),
            (10, 'First Move'),
        ],
    },
    "IPLANKED": {
        "name": 'Plank',
        "unit_singular": 'second',
        "unit_plural": 'seconds',
        "row_type": 'plank_users',
        "synonyms": 'plank, planking, planked, plank hold',
        "family": 'strength',
        "tone": (  # skill, with record language scoped
            'High-energy and celebratory. Every hold gets full respect '
            'regardless of duration -- 10 seconds and 3 minutes are both wins. '
            'PR language is welcome when the session numbers earn it. '
            'Theatrical record language -- thrones, rulers, coronations -- is '
            'for an ACTUAL channel record only and must never appear for an '
            'ordinary hold or for a tier crossing. No streak-shaming, ever. '
        ),
        "tiers": [  # 10 rungs, highest first
            (500, 'Time Stops For You'),
            (300, 'Dean'),
            (200, 'Core Faculty'),
            (150, 'Plank Professor'),
            (100, 'Plank 501'),
            (50, 'Plank 401'),
            (25, 'Plank 301'),
            (10, 'Plank 201'),
            (3, 'Plank 101'),
            (1, 'Enrolled'),
        ],
    },
    "IYOGA": {
        "name": 'Yoga',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'yoga_users',
        "synonyms": 'yoga, yoga session, asana',
        "family": 'stillness',
        "tone": (  # skill
            'Calm, grounding. Celebrate showing up on the mat, not flexibility or pose '
            'difficulty. No competitive language even with a longest-session record. '
        ),
        "tiers": [  # 10 rungs, highest first
            (20000, 'Transcendent'),
            (10000, 'The Grounded One'),
            (5000, 'Quiet Master'),
            (2500, 'Inner Architect'),
            (1500, 'Still Warrior'),
            (500, 'Rooted Flow'),
            (200, 'Steady Practice'),
            (100, 'Mat Regular'),
            (30, 'Finding Balance'),
            (10, 'First Pose'),
        ],
    },
    "IMEDITATE": {
        "name": 'Meditation',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'meditate_users',
        "synonyms": 'meditate, meditation, meditated, mindfulness',
        "family": 'stillness',
        "tone": (  # skill
            'Quiet, unhurried, almost hushed — should feel distinctly different from '
            'every other bot message. Celebrate the discipline of sitting, not duration. '
            'Never say "crushed" or "smashed. '
        ),
        "tiers": [  # 11 rungs, highest first
            (20000, 'The Void'),
            (10000, 'Silence Itself'),
            (5000, 'The Unshaken Mind'),
            (2500, 'Thought Transcender'),
            (1500, 'Deep Calm'),
            (500, 'Steady Stillness'),
            (200, 'Quiet Mind'),
            (100, 'Mindful Regular'),
            (30, 'Finding Stillness'),
            (10, 'First Long Sit'),
            (5, 'Eye Closed'),
        ],
    },
    "ISOLITUDE": {
        "name": 'Solitude',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'solitude_users',
        "synonyms": 'solitude, alone time, quiet time',
        "family": 'stillness',
        "tone": (  # skill
            'Reflective, respectful. No cheerleading energy — more a quiet nod of '
            'acknowledgment. Avoid making it feel observed or judged; this is someone '
            'choosing quiet on purpose. '
        ),
        "tiers": [],   # no ladder defined -- tier stays "none"
    },
    "IJOURNAL": {
        "name": 'Journaling',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'journal_users',
        "synonyms": 'journal, journaling, journaled, wrote',
        "family": 'stillness',
        "tone": (  # added
            'Quiet and thoughtful. Celebrate the act of sitting down to write, never the '
            'volume or quality of what was written. '
        ),
        "tiers": [  # 10 rungs, highest first -- minutes, same scale as yoga
            (20000, 'The Chronicler'),
            (10000, 'The Archivist'),
            (5000, 'Ink Unbroken'),
            (2500, 'Deep Reflection'),
            (1500, 'Steady Pen'),
            (500, 'Daily Ink'),
            (200, 'Finding Words'),
            (100, 'Journal Regular'),
            (30, 'Warming the Pen'),
            (10, 'First Entry'),
        ],
    },
    "IWRITE": {
        "name": 'Writing',
        "unit_singular": 'page',
        "unit_plural": 'pages',
        "row_type": 'write_users',
        "synonyms": 'write, writing, wrote, pages, draft, drafted',
        "family": 'stillness',
        "tone": (  # added
            'Quiet and thoughtful. Celebrate the pages written as evidence that they '
            'showed up to write, never as proof of quality. Keep the focus on the '
            'practice, not whether the writing was good. '
        ),
        "tiers": [  # 10 rungs, highest first -- pages
            (5000, 'The Manuscript'),
            (2500, 'The Scribe'),
            (1000, 'Ink River'),
            (500, 'Page Builder'),
            (250, 'Steady Draft'),
            (100, 'Writing Regular'),
            (50, 'Finding the Line'),
            (25, 'Pages Taking Shape'),
            (10, 'First Chapter'),
            (1, 'First Page'),
        ],
    },
    "IREAD": {
        "name": 'Reading',
        "unit_singular": 'page',
        "unit_plural": 'pages',
        "row_type": 'read_users',
        "synonyms": 'read, reading, book, pages',
        "family": 'habit',
        "tone": (  # added
            'Calm and warm. Celebrate the habit of reading, not the page count. Ten '
            'pages and a hundred are both a win. '
        ),
        "tiers": [  # 10 rungs, highest first -- pages
            (50000, 'The Library'),
            (25000, 'Shelf Conqueror'),
            (10000, 'Voracious'),
            (5000, 'Bookworm Ascendant'),
            (2500, 'Chapter Devourer'),
            (1000, 'Steady Reader'),
            (400, 'Page Regular'),
            (150, 'Getting Into It'),
            (50, 'First Chapters'),
            (10, 'First Pages'),
        ],
    },
    # The trigger word is `iprayanam`. Triggers are matched on their start, so `iprayanama`
    # logs here as well. The old `ibreath` words no longer do (RETIRED_TRIGGERS). `iboxbreath`,
    # the guided session (ibreath/ibreath.py), is a separate thing and does not begin with this.
    # `row_type` is what the table stores, so it keeps its old name: every existing row,
    # streak and record is filed under it.
    "IPRAYANAM": {
        "name": 'Pranayama',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'breathe_users',
        # Only the extractor reads these, to match a message to the activity. Nobody sees them.
        "synonyms": 'pranayama, pranayam, prayanama, prayanam, breathwork, breath work, breathing',
        "family": 'stillness',
        "tone": (  # added
            'Hushed and unhurried, close to the meditation voice. Celebrate the pause '
            "itself. Never say 'crushed' or 'smashed'. "
        ),
        # Cumulative minutes. Sized for about six minutes a day: the first rung is a couple
        # of days in, the next a week, and the top one is nine years of it. KEEP IN STEP
        # with BREATHE_TIERS in ibreath/ibreath.py, which logs a guided session the same way.
        "tiers": [  # 10 rungs, highest first -- minutes
            (20000, 'Unhurried'),
            (10000, 'The Quiet Between'),
            (5000, 'Prana Keeper'),
            (2500, 'Still Water'),
            (1500, 'Deep Exhale'),
            (500, 'Calm Anchor'),
            (200, 'Easy Rhythm'),
            (100, 'Steady Practice'),
            (30, 'Slowing Down'),
            (10, 'First Pause'),
        ],
    },
    "ICHANT": {
        "name": 'Chanting',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'chant_users',
        "synonyms": 'chant, chanting, chanted, mantra, mantras',
        "family": 'stillness',
        "tone": (  # added
            'Calm and devotional without being ornate. Celebrate the time spent in '
            'repetition and focus, not volume, skill or intensity. Keep it gentle, '
            'close to the meditation voice. '
        ),
        "tiers": [  # 10 rungs, highest first -- minutes
            (20000, 'Resonance'),
            (10000, 'The Steady Voice'),
            (5000, 'Mantra Keeper'),
            (2500, 'Deep Repetition'),
            (1500, 'Focused Sound'),
            (500, 'Chant Regular'),
            (200, 'Finding Rhythm'),
            (100, 'Voice Returning'),
            (30, 'First Repetition'),
            (10, 'First Chant'),
        ],
    },
    # The trigger word is `eyepushups`, with no leading `i`: the key is the word people type,
    # and detect() matches on it as it matches every other. It is a set of eye exercises --
    # moving the eyes left and right, focusing on something distant -- done for a few minutes,
    # so it is logged in minutes, unlike `ipushup`, which counts reps. The two are separate.
    "EYEPUSHUPS": {
        "name": 'Eye Pushups',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'eyepushups_users',
        # Only the extractor reads these, to match a message to the activity. Nobody sees them.
        "synonyms": ('eye pushups, eye pushup, eye push-ups, eye push ups, eyepushups, '
                     'eye exercise, eye exercises, eye yoga, eye movements'),
        "family": 'stillness',
        "tone": (  # added
            'Calm and unhurried, close to the yoga voice. Celebrate giving the eyes a few '
            'minutes of movement and rest, not volume or intensity. Keep it light and plain, '
            'never clinical and never medical advice. '
        ),
        # Cumulative minutes. Sized for about three minutes a day: the first rung is a week
        # or so in, and the top one is seven years of it.
        "tiers": [  # 10 rungs, highest first -- minutes
            (8000, 'Clear Sight'),
            (4000, 'The Long View'),
            (2000, 'Far Horizon'),
            (1000, 'Steady Gaze'),
            (600, 'Sharp Focus'),
            (300, 'Easy Focus'),
            (150, 'Soft Gaze'),
            (75, 'Near and Far'),
            (30, 'Left and Right'),
            (10, 'First Focus'),
        ],
    },
    "IHYDRATE": {
        "name": 'Hydration',
        "unit_singular": 'glass',
        "unit_plural": 'glasses',
        "row_type": 'hydrate_users',
        "synonyms": 'hydrate, water, drank water, glasses of water',
        "family": 'habit',
        "tone": (  # added
            'Light, warm, faintly amused at how mundane it is. Frame as basic '
            'self-maintenance done well. No hype, no records. '
        ),
        "tiers": [],   # no ladder defined -- tier stays "none"
    },
    "ISLEEP": {
        "name": 'Sleep',
        "unit_singular": 'hour',
        "unit_plural": 'hours',
        "row_type": 'sleep_users',
        "synonyms": 'sleep, slept, sleeping, hours of sleep',
        "family": 'habit',
        "tone": (  # added
            'Calm and reassuring. Celebrate rest as real recovery work, never as '
            'laziness or as a number to beat. Never imply more hours is better. '
        ),
        "tiers": [],   # no ladder defined -- tier stays "none"
    },
    "ILEARN": {
        "name": 'Learning',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'learn_users',
        "synonyms": 'learn, learning, learned, studied, studying',
        "family": 'habit',
        "tone": (  # added
            'Curious and encouraging. Celebrate showing up to learn, not the subject or '
            'the duration. '
        ),
        "tiers": [],   # no ladder defined -- tier stays "none"
    },
    "ISKETCH": {
        "name": 'Sketching',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'sketch_users',
        "synonyms": 'sketch, sketching, sketched, drawing, drew, doodle, doodling, doodled',
        "family": 'stillness',
        "tone": (  # added
            'Quiet and encouraging, focused on the practice of putting pencil to paper. '
            'Celebrate the minutes spent drawing, never the subject chosen or whether the '
            'sketch came out well. A rushed five minutes counts exactly as much as a '
            'careful hour. '
        ),
        "tiers": [  # 10 rungs, highest first -- minutes, same scale as journaling
            (20000, 'Master of Line'),
            (10000, 'The Illustrator'),
            (5000, 'Line Unbroken'),
            (2500, 'Deep Practice'),
            (1500, 'Steady Hand'),
            (500, 'Daily Lines'),
            (200, 'Finding the Line'),
            (100, 'Sketch Regular'),
            (30, 'Warming the Hand'),
            (10, 'First Lines'),
        ],
    },
    "IPAINT": {
        "name": 'Painting',
        "unit_singular": 'minute',
        "unit_plural": 'minutes',
        "row_type": 'paint_users',
        "synonyms": 'paint, painting, painted, watercolour, watercolor, acrylics, oils, gouache',
        "family": 'stillness',
        "tone": (  # added
            'Warm and unhurried. Celebrate the time spent painting as evidence they '
            'showed up to the easel, never the result on the canvas or the medium used. '
            'Ten minutes and two hours are both a win. '
        ),
        "tiers": [  # 10 rungs, highest first -- minutes, same scale as journaling
            (20000, 'The Master'),
            (10000, 'The Painter'),
            (5000, 'Canvas Unbroken'),
            (2500, 'Deep Colour'),
            (1500, 'Steady Brush'),
            (500, 'Daily Canvas'),
            (200, 'Finding the Palette'),
            (100, 'Studio Regular'),
            (30, 'Warming the Brush'),
            (10, 'First Strokes'),
        ],
    },
    "IFAST": {
        "name": 'Fasting',
        "unit_singular": 'hour',
        "unit_plural": 'hours',
        "row_type": 'fast_users',
        "synonyms": ('fast, fasting, fasted, intermittent fasting, '
                     'eating window, fasting window, 16:8, 18:6'),
        "family": 'habit',
        "tone": (  # non-competitive, same register as sleep
            'Calm and reassuring, never competitive. Celebrate keeping an eating '
            'window as real self-care, not as a number to beat. Every window gets '
            'the same calm respect regardless of length -- a 13-hour fast and an '
            '18-hour fast are both fine, ordinary wins. No PR or record language, '
            'no theatrical framing, even for a channel record or a tier crossing. '
            'Never frame it around hunger or willpower, never imply a longer '
            'window is better, never nudge anyone to fast longer, and never give '
            'dietary or medical advice. '
        ),
        "tiers": [  # 10 rungs, highest first -- hours, cumulative consistency
            (20000, 'Effortless Rhythm'),
            (10000, 'The Practiced'),
            (5000, 'Locked Rhythm'),
            (2500, 'Deep Routine'),
            (1500, 'Steady Window'),
            (500, 'Clockwork'),
            (200, 'Finding the Rhythm'),
            (100, 'Window Keeper'),
            (48, 'Settling In'),
            (12, 'First Window'),
        ],
    },
    "ICOLDSHOWER": {
        "name": 'Cold Shower',
        "unit_singular": 'shower',
        "unit_plural": 'showers',
        "row_type": 'cold_shower_users',
        "synonyms": ('cold shower, cold showers, icy shower, ice shower, '
                     'cold rinse, cold shower challenge'),
        "family": 'habit',
        "tone": (
            'Calm and matter-of-fact, never competitive. Celebrate stepping '
            'into the cold as a small act of discipline, not toughness or an '
            'extreme feat. This only tracks that they did it, never how long '
            'it lasted -- every shower gets the same steady respect. No PR or '
            'record language, no theatrical framing, even for a channel '
            'record or a tier crossing. Never dare anyone to go colder or '
            'longer, and never give health or medical advice about cold '
            'exposure. '
        ),
        "tiers": [  # 10 rungs, highest first -- a count of showers, not a duration
            (1000, 'Absolute Zero'),
            (500, 'Ice Discipline'),
            (250, 'Deep Freeze'),
            (100, 'Frost Forged'),
            (50, 'Steady Chill'),
            (25, 'Cold Regular'),
            (10, 'Finding the Cold'),
            (5, 'Warming to It'),
            (3, 'First Week'),
            (1, 'First Plunge'),
        ],
    },
}


TIER_BASIS = "cumulative"


NO_TIER = "none"


UNRANKED = "Not Started"


def as_date(value):
    """Parse whatever the table hands back into a date, or None."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(text[:len(fmt) + 6], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


_SAT_EPOCH = date(2024, 1, 6)


_SUN_EPOCH = date(2024, 1, 7)


def business_day_gap(last_updated, today):
    """Days since the last log, not counting weekends.

    Ported from the recipe's day_gap formula. Two rules matter and both are
    deliberate: a post made ON a weekend always reports 0, so weekends can
    neither break a streak nor advance one; and weekend days inside a span are
    subtracted, so Friday to Monday is 1, not 3.
    """
    if today.weekday() in (5, 6):          # Saturday or Sunday
        return 0
    last = as_date(last_updated)
    if last is None:
        return 0

    raw = (today - last).days
    saturdays = ((today - _SAT_EPOCH).days // 7) - ((last - _SAT_EPOCH).days // 7)
    sundays = ((today - _SUN_EPOCH).days // 7) - ((last - _SUN_EPOCH).days // 7)
    return raw - saturdays - sundays


def tier_for(keyword, value):
    """Tier name for a value on this activity's ladder."""
    ladder = ACTIVITIES.get(keyword, {}).get("tiers") or []
    if not ladder:
        return NO_TIER
    for threshold, name in ladder:
        if int(value or 0) >= threshold:
            return name
    return UNRANKED


def stored_sessions(row):
    """The whole session list of a row, joined from every column it is spread over.

    Returns (text, parts): `parts` is how many columns held any of it, which the next write
    needs in order to clear a column it no longer fills. A row that only ever used `total`
    comes back exactly as it was stored.
    """
    pieces = [str(row.get(column) or "") for column in TOTAL_COLUMNS]
    held = [i for i, piece in enumerate(pieces) if piece.strip()]
    if not held:
        return str(row.get("total") or ""), 1
    return ",".join(pieces[i] for i in held), held[-1] + 1


def split_sessions(text, chunk=COLUMN_CHUNK, columns=len(TOTAL_COLUMNS)):
    """The session list cut for storage: (pieces, dropped).

    Cut only at commas, so a number is never split, and the separating comma is dropped
    from the pieces because stored_sessions puts it back: ",".join(pieces) == text exactly.
    If the list cannot fit even across every column, the OLDEST sessions are dropped (and
    counted) rather than the write being refused, which would lose the newest one.
    """
    text = str(text or "")
    dropped = 0
    while True:
        pieces, rest = [], text
        while len(rest) > chunk:
            cut = rest.rfind(",", 0, chunk + 1)
            if cut <= 0:
                cut = chunk                       # one token longer than a column: cannot happen
            pieces.append(rest[:cut])
            rest = rest[cut + 1:]
        pieces.append(rest)
        if len(pieces) <= columns:
            return pieces, dropped
        head, _, text = text.partition(",")       # too long even for every column: drop the oldest
        dropped += 1


def split_numbers(value):
    """'40,28,45' -> [40.0, 28.0, 45.0]"""
    out = []
    for part in str(value or "").split(","):
        try:
            out.append(float(part.strip()))
        except ValueError:
            pass
    return out


def split_dates(value):
    return [p.strip() for p in str(value or "").split(",") if p.strip()]


def append_day(existing, day):
    """Add today to a comma-separated date list, once, keeping the tail."""
    days = split_dates(existing)
    iso = day.isoformat()
    if iso in days:
        return ",".join(days)
    return ",".join((days + [iso])[-HEATMAP_KEEP_DAYS:])


def tidy(number):
    return int(number) if float(number).is_integer() else round(float(number), 2)


def is_golden(row, message_ts, today):
    """Rare recognition: roughly 6 posts in 100, never twice inside a week.

    The 6-in-100 comes from the last two digits of the Slack timestamp, which
    is effectively random. Ported unchanged.
    """
    try:
        if int(str(message_ts)[-2:]) >= GOLDEN_TS_CUTOFF:
            return False
    except (ValueError, TypeError):
        return False
    last = as_date((row or {}).get("last_golden_date"))
    if last is None:
        return True
    return (today - last).days >= GOLDEN_COOLDOWN_DAYS


RENAMED_TIERS = {
    "First Breath": "First Pause",
    "Steady Breath": "Steady Practice",
    "Breath Keeper": "Prana Keeper",
}


def classify(row, count, message_ts, today, new_tier):
    """What kind of event is this post?

    Returns a dict, never raises. `row` is None or {} for a first-timer.
    """
    prior_tier = str((row or {}).get("plank_tier") or "")
    prior_tier = RENAMED_TIERS.get(prior_tier, prior_tier)
    tier_changed = bool(row) and prior_tier != str(new_tier)

    if row and str(row.get("last_processed_ts") or "") == str(message_ts):
        return {
            "outcome": "duplicate", "gap": None, "tier_changed": False,
            "golden": False, "streak": int(row.get("current_streak") or 0),
            "daily_count": int(row.get("daily_post_count") or 0),
            "previous_tier": prior_tier,
        }

    if not row:
        return {
            "outcome": "first_timer", "gap": None, "tier_changed": True,
            "golden": False, "streak": 1, "daily_count": 1, "previous_tier": "",
        }

    streak = int(row.get("current_streak") or 0)
    daily = int(row.get("daily_post_count") or 0)
    credits = int(row.get("freeze_credits") or 0)
    heatmap = split_dates(row.get("heatmap_dates"))
    # The most recent date actually posted -- NOT row["updated_at"], which is
    # deliberately left untouched by a weekend post (so weekends can't move a
    # streak) and would otherwise make a second Saturday post look like it
    # follows Friday instead of the Saturday post right before it.
    #
    # The LATEST date in the list, not its last entry: append_day adds a
    # back-filled day at the end, so after "today, then Monday" the last entry
    # is Monday -- and a second post today was then read as history being
    # filled in rather than a second log of the day.
    logged_days = [d for d in (as_date(x) for x in heatmap) if d]
    last_day = max(logged_days) if logged_days else None

    # "Posted again today" has to be judged on the calendar date itself, not
    # on business_day_gap -- that function deliberately reports 0 for ANY
    # weekend post, last update or no, purely so weekends can't move a
    # streak. Reusing it here mistook a person's first Saturday post of the
    # week for a second log, because their last update (Friday) made the raw
    # gap moot. today.isoformat() already lands in heatmap_dates from every
    # single post regardless of weekday, so it is the one honest signal for
    # "this exact date has been logged before".
    already_logged = today.isoformat() in heatmap

    if already_logged:
        if last_day is not None and today == last_day:
            # A genuine repeat of the day just posted. Streak does not move;
            # the count of posts does. Golden is never awarded on a repeat.
            nth = daily + 1
            outcome = ("double_down" if nth == 2 else
                       "beast_mode" if nth >= 3 else "continuing")
            return {"outcome": outcome, "gap": 0, "tier_changed": tier_changed,
                    "golden": False, "streak": streak, "daily_count": nth,
                    "previous_tier": prior_tier}
        # Logged before, but not the most recent day -- filling in history.
        # Earns the volume and the session credit but must not disturb a
        # streak that has already moved past it.
        return {"outcome": "backfill", "gap": -1, "tier_changed": tier_changed,
                "golden": False, "streak": streak, "daily_count": daily,
                "previous_tier": prior_tier}

    if last_day is not None and today < last_day:
        # An earlier day than the last update, never logged before -- also
        # history being filled in. Plain date comparison, not the
        # weekend-distorted gap, since a never-seen Saturday from three
        # weeks ago is still the past regardless of what day it falls on.
        return {"outcome": "backfill", "gap": -1, "tier_changed": tier_changed,
                "golden": False, "streak": streak, "daily_count": daily,
                "previous_tier": prior_tier}

    golden = is_golden(row, message_ts, today)
    gap = business_day_gap(row.get("updated_at"), today)

    if gap == 0:
        # A genuinely new day that happens to land on a weekend -- the
        # streak neither advances nor breaks, but it is still that day's
        # first post, not a repeat of the last one.
        return {"outcome": "continuing", "gap": 0, "tier_changed": tier_changed,
                "golden": golden, "streak": streak, "daily_count": 1,
                "previous_tier": prior_tier}

    if gap == 1:
        nxt = streak + 1
        outcome = "milestone" if nxt in STREAK_MILESTONES else "continuing"
        return {"outcome": outcome, "gap": 1, "tier_changed": tier_changed,
                "golden": golden, "streak": nxt, "daily_count": 1,
                "previous_tier": prior_tier}

    if gap == 2 and credits > 0:
        return {"outcome": "freeze_used", "gap": 2, "tier_changed": tier_changed,
                "golden": golden, "streak": streak + 1, "daily_count": 1,
                "previous_tier": prior_tier}

    return {"outcome": "comeback", "gap": gap, "tier_changed": tier_changed,
            "golden": golden, "streak": 1, "daily_count": 1,
            "previous_tier": prior_tier}


def next_row(row, event, ctx):
    """The fields to write back, keyed by column name.

    ctx carries: keyword, row_type, user_id, user_name, count, max_of_this_set,
    new_tier, message_ts, today, source.
    """
    today = ctx["today"]
    count = int(ctx["count"] or 0)
    set_max = int(ctx["max_of_this_set"] or 0)
    outcome = event["outcome"]

    # A freeze credit is granted on a tier change. Kept as the recipe had it:
    # this assigns rather than increments, so credits are a flag, not a bank.
    credits = 1 if event["tier_changed"] else 0

    fields = {
        "record_key": "{}_{}".format(ctx["row_type"], ctx["user_id"]),
        "row_type": ctx["row_type"],
        "id": ctx["user_id"],
        "name": ctx["user_name"],
        "last_processed_ts": str(ctx["message_ts"]),
        "plank_tier": ctx["new_tier"],
        "freeze_credits": credits,
        "current_value": count,
        "max_of_this_set": set_max,
        "daily_post_count": event["daily_count"],
        "current_streak": event["streak"],
    }

    if not row:                                    # first-timer
        fields.update({
            "first_seen": today.isoformat(),
            "updated_at": today.isoformat(),
            "longest_streak": 1,
            "total_planks": 1,
            "week_count": 1,
            "is_private": ctx.get("source") == "dm",
            "leaderboard_optout": False,
            "personal_best_single_set": set_max,
            "plank_duration": count,
            "heatmap_dates": today.isoformat(),
            "total": str(count),
            "direct_grant_count": count,
        })
        return fields

    prior_best_set = int(row.get("personal_best_single_set") or 0)
    prior_best_day = int(row.get("plank_duration") or 0)
    prior_total = row.get("total")
    prior_grant = int(row.get("direct_grant_count") or 0)

    # Multiple posts on the same calendar day are one day's effort, not
    # separate days -- 30 in the morning and 45 that evening is a 75 day, not
    # a fresh "best" of 45. current_value carries today's running total
    # forward between posts and resets the moment the date actually changes,
    # so plank_duration (the single-day record) is judged on the day's sum.
    same_day = as_date(row.get("updated_at")) == today
    day_total = (int(row.get("current_value") or 0) + count) if same_day else count

    fields.update({
        "total_planks": int(row.get("total_planks") or 0) + 1,
        "week_count": int(row.get("week_count") or 0) + 1,
        "personal_best_single_set": max(set_max, prior_best_set),
        "current_value": day_total,
        "plank_duration": max(day_total, prior_best_day),
        "heatmap_dates": append_day(row.get("heatmap_dates"), today),
        "total": ("{},{}".format(prior_total, count) if str(prior_total or "").strip()
                  else str(count)),
        "direct_grant_count": prior_grant + count,
    })

    if outcome == "backfill" or outcome in ("double_down", "beast_mode") \
            or event["gap"] == 0:
        # Same day, or an earlier one being filled in: the volume and the
        # session count move, the streak and updated_at do not.
        fields["longest_streak"] = int(row.get("longest_streak") or 0)
        fields["current_streak"] = int(row.get("current_streak") or 0)
        if outcome == "backfill":
            fields["daily_post_count"] = int(row.get("daily_post_count") or 0)
        return fields

    fields["updated_at"] = today.isoformat()
    fields["longest_streak"] = (int(row.get("longest_streak") or 0)
                                if outcome == "comeback"
                                else max(int(row.get("longest_streak") or 0), event["streak"]))

    if event["golden"]:
        fields["last_golden_date"] = today.isoformat()
        fields["golden_dates"] = append_day(row.get("golden_dates"), today)

    return fields


def coerce_value(name, value):
    """Cast a value to the column's declared type.

    The data table rejects the entire document if one field is the wrong type,
    so a single int in a string column loses the whole write.
    """
    kind = COLUMN_TYPES.get(name, "string")
    if value is None:
        return None
    try:
        if kind == "integer":
            return int(round(float(value)))
        if kind == "number":
            return float(value)
        if kind == "boolean":
            if isinstance(value, str):
                return value.strip().lower() in ("true", "1", "yes")
            return bool(value)
    except (TypeError, ValueError):
        return value
    # string and date columns both travel as text
    return value if isinstance(value, str) else str(value)


def _send_json(url, headers, payload, method="POST", timeout=HTTP_TIMEOUT):
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8")), None
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        return None, "HTTP {} {} {}: {}".format(error.code, method,
                                                url.split("/")[2], detail)
    except Exception as error:                                    # noqa: BLE001
        return None, "{}: {}".format(type(error).__name__, str(error)[:200])


def _post_json(url, headers, payload, timeout=HTTP_TIMEOUT):
    return _send_json(url, headers, payload, "POST", timeout)


CHALLENGE_ROW = "challenge"


CHALLENGE_COLUMNS = {
    "record_key": "81f48f77-2849-428a-b84d-1f11ff301b83",
    "row_type": "61b928b9-46b7-430c-a40f-873b187591e2",
    "id": "3edd5f8c-137d-46fd-966e-b067f2772838",
    "name": "aa7e6bf6-4cf7-4830-bade-38a1ccc710cd",
    "group_id": "4c96f075-78db-41ac-bfc2-6ac195b8df2c",
    "member_name": "bc214e7f-c007-4fd7-ac0e-6367b1e4098f",
    "description": "3d9e2f48-f2b0-457e-9666-5cada51a32b4",
    "grant_type": "355e769f-0aa3-46be-bea3-5c2b3442f658",
    "min_planks": "c44b962d-10d4-424d-b4a2-afb9cf5a9b8d",
    "group_grant_count": "02bf729f-8a19-4542-a8e4-a1b88405f3d5",
    "created_at": "d0b48b75-2fbf-44db-a36a-cc0a1e46036c",
    "day": "5cfe9bc1-cc32-4a5b-9cc6-4f6682cb7a4b",
    "status": "863a9d40-87a7-49ff-ba40-32858e62cd48",
    "source_ref": "e530be4a-68dc-4e9a-ad1f-2dbb8af3abf1",
    "slack_channel_id": "7101072d-867b-4104-a1e4-ef6611adaaa9",
}


WEEKLY_KEY = "wc"


WEEKLY_COUNTS_KEY = "wc_counts"


WEEKLY_KEEP = 12


def weekly_document(raw):
    """The json object held in the column: {} when it is empty, None when it holds anything
    else (which is then never overwritten)."""
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def weekly_entries(raw):
    """The weekly entries in the column, oldest first. One that cannot be read is skipped."""
    out = []
    for entry in (weekly_document(raw) or {}).get(WEEKLY_KEY) or []:
        try:
            if (isinstance(entry, dict) and entry["post"] and as_date(entry["from"])
                    and as_date(entry["to"]) and int(entry["goal"]) > 0
                    and int(entry["base"]) >= 0):
                out.append(entry)
        except (KeyError, TypeError, ValueError):
            continue
    return out


def weekly_entry_from(raw):
    """One entry held on its own as json (as a weekly_accept row holds it), or None."""
    try:
        found = weekly_entries(json.dumps({WEEKLY_KEY: [json.loads(raw or "")]}))
    except ValueError:
        return None
    return found[0] if found else None


def weekly_counts(raw):
    """(accepted, cleared): how many weekly challenges the row has taken on and cleared, ever."""
    counts = (weekly_document(raw) or {}).get(WEEKLY_COUNTS_KEY)
    counts = counts if isinstance(counts, dict) else {}

    def number(name):
        try:
            return max(0, int(counts.get(name) or 0))
        except (TypeError, ValueError):
            return 0
    return number("accepted"), number("cleared")


WEEKLY_ACCEPT_ROW = "weekly_accept"


LOOKUP_FAILED = object()


QUERY_MAX_PAGES = 50


class Table(object):
    """Workato data table access, by column name rather than UUID."""

    def __init__(self, token):
        self.headers = {"Authorization": "Bearer {}".format(token),
                        "Content-Type": "application/json"}
        self.errors = []
        self.written = 0
        self.read_failed = False

    def _decode(self, body):
        """The query endpoint returns schema and data as arrays-of-arrays."""
        columns = [f.get("name") for group in body.get("schema", []) for f in group]
        rows = []
        for row in body.get("data", []):
            decoded = dict(zip(columns, [v for group in row for v in group]))
            if "total" in decoded:
                # From here on `total` is the WHOLE list, wherever it is stored.
                decoded["total"], decoded["_total_parts"] = stored_sessions(decoded)
            rows.append(decoded)
        return rows

    def query(self, where, select=None, limit=200, every=False):
        """`every` follows continuation tokens to the last page; without it only the
        first `limit` rows come back, which is right for a lookup of one row and wrong
        for anything that sums or ranks a whole activity."""
        if select and "total" in select:
            # `total` is only the first part of the list: ask for the rest of it too.
            select = list(select) + [c for c in TOTAL_COLUMNS[1:] if c not in select]
        payload = {"where": where, "limit": limit}
        if select:
            payload["select"] = select
        self.read_failed = False
        rows = []
        for _page in range(QUERY_MAX_PAGES):
            body, error = _post_json(TABLE_QUERY_URL, self.headers, payload)
            if error:
                # A partial read is treated as a failed one: half a channel would
                # hand out records and rankings that are not true.
                self.errors.append("table.query " + error)
                self.read_failed = True
                return []
            rows.extend(self._decode(body))
            token = body.get("continuation_token") if every else None
            if not token:
                break
            payload["continuation_token"] = token
        return rows

    def row_for(self, row_type, user_id):
        """The person's row for this activity, including its $record_id.

        Deliberately no `select` here: the update path needs $record_id, and
        narrowing the projection is not worth risking losing it for one row.

        Returns LOOKUP_FAILED -- not None -- when the read itself failed. The
        two are not the same thing: None means "no row yet" and leads to a
        create, so a network blip returning None would enrol a five-year member
        as a first-timer and write a fresh row over their history.
        """
        rows = self.query({"$and": [{"row_type": {"$eq": row_type}},
                                    {"id": {"$eq": user_id}}]}, limit=1)
        if self.read_failed:
            return LOOKUP_FAILED
        return rows[0] if rows else None

    def open_challenges(self, user_id):
        """All of this person's open challenges, in one query.

        Fetched once per message and filtered per activity in memory -- a query
        per logged activity would triple the table reads on a message that logs
        three things, for no new information.

        Returns [] on a read failure, which is the safe direction: a missed
        challenge is a missed celebration, while a phantom one would announce
        something that did not happen.
        """
        rows = self.query({"$and": [{"row_type": {"$eq": CHALLENGE_ROW}},
                                    {"id": {"$eq": user_id}},
                                    {"status": {"$eq": "open"}}]},
                          limit=50)
        return [] if self.read_failed else rows

    def weekly_pending(self, user_id, row_type, today):
        """Weekly-challenge entries this person accepted for an activity they had not logged
        yet, so there was no row to hold them. Read only when a first log is about to create
        that row; whatever cannot be read is simply not there."""
        rows = self.query({"$and": [{"row_type": {"$eq": WEEKLY_ACCEPT_ROW}},
                                    {"group_id": {"$eq": user_id}},
                                    {"grant_type": {"$eq": row_type[:-len("_users")]}}]},
                          limit=50)
        if self.read_failed:
            return []
        waiting = [weekly_entry_from(row.get("content")) for row in rows]
        return [e for e in waiting if e and e.get("state") == "open"
                and as_date(e["to"]) >= today]

    def weekly_accepted(self, user_id, today):
        """Every weekly goal this person has taken on whose week has not ended, from their
        acceptance rows: weekly_challenge.py writes one per goal, whether or not a row of theirs
        holds it too. Its entry there is the copy as first made, so its state says nothing.
        None if the read failed."""
        rows = self.query({"$and": [{"row_type": {"$eq": WEEKLY_ACCEPT_ROW}},
                                    {"group_id": {"$eq": user_id}}]}, every=True)
        if self.read_failed:
            return None
        entries = [weekly_entry_from(row.get("content")) for row in rows]
        return [e for e in entries if e and as_date(e["to"]) >= today]

    def close_challenge(self, challenge, status="done"):
        """Mark it settled. Only the status column is touched."""
        record_id = challenge.get("$record_id")
        if not record_id:
            self.errors.append("challenge has no $record_id")
            return False
        body, error = _send_json(
            TABLE_RECORD_URL.format(record_id), self.headers,
            {"document": {"$" + CHALLENGE_COLUMNS["status"]: status}}, "PUT")
        if error:
            self.errors.append("challenge.close " + error)
            return False
        return True

    def channel_best(self, row_type):
        """Records and the volume standings, from one call.

        `total` costs nothing extra here and gives the leaderboard position
        needed for the "how far to the next person" nudge.
        """
        rows = self.query({"row_type": {"$eq": row_type}},
                          select=["id", "name", "plank_duration",
                                  "personal_best_single_set", "total",
                                  "leaderboard_optout"],
                          limit=200, every=True)
        # Anyone opted out is left out of everything here, as they are on the
        # leaderboard and in the channel summary: they hold no channel record,
        # are never named as the one who held it, and are not counted.
        rows = [r for r in rows if not r.get("leaderboard_optout")]
        # The channel's best day is its biggest single log -- the figure the leaderboard
        # and the records email show -- not a day's posts added together, which is what
        # plank_duration holds and what personal bests are judged on.
        biggest = {id(r): int(max(split_numbers(r.get("total")) or [0])) for r in rows}
        day = max(biggest.values() or [0])
        holder = next((r.get("name") for r in rows if biggest[id(r)] == day and day), "")
        day_holder_id = next((r.get("id") for r in rows
                              if biggest[id(r)] == day and day), "")
        best_set = max([int(r.get("personal_best_single_set") or 0) for r in rows] or [0])
        set_holder = next((r.get("name") for r in rows
                           if int(r.get("personal_best_single_set") or 0) == best_set
                           and best_set), "")

        # One entry per person. A duplicate row would otherwise put someone on
        # the board twice and split their total across both.
        by_person = {}
        for r in rows:
            uid = r.get("id") or ""
            entry = by_person.setdefault(
                uid, {"id": uid, "name": r.get("name") or "", "total": 0})
            entry["total"] += int(sum(split_numbers(r.get("total"))))
        standings = sorted(by_person.values(), key=lambda e: -e["total"])

        return {"day": day, "set": best_set, "holder": holder,
                "day_holder_id": day_holder_id, "set_holder": set_holder,
                "people": len(rows), "standings": standings}

    def _document(self, fields, parts_before=1):
        """Field UUIDs are addressed as $uuid; resolved here and nowhere else.

        `total` is the whole session list and is cut across TOTAL_COLUMNS here.
        `parts_before` is how many of those columns the row used until now, so a column the
        list no longer reaches is cleared instead of left holding stale sessions.
        """
        document = {}
        for name, value in fields.items():
            if name == "total":
                pieces, dropped = split_sessions(value)
                if dropped:
                    self.errors.append(
                        "total: {} oldest session(s) dropped, the list is past {:,} characters".format(
                            dropped, TOTAL_CAPACITY))
                for index in range(max(len(pieces), parts_before)):
                    document["$" + COLUMNS[TOTAL_COLUMNS[index]]] = (
                        pieces[index] if index < len(pieces) else "")
                continue
            uuid = COLUMNS.get(name)
            if uuid is None:
                self.errors.append("write: unknown column " + name)
                continue
            document["$" + uuid] = coerce_value(name, value)
        return document

    def create(self, fields):
        body, error = _send_json(TABLE_RECORDS_URL, self.headers,
                                 {"document": self._document(fields)}, "POST")
        if error:
            self.errors.append("table.create " + error)
            return False
        self.written += 1
        return True

    def update(self, record_id, fields, parts_before=1):
        if not record_id:
            self.errors.append("table.update called without a $record_id")
            return False
        body, error = _send_json(TABLE_RECORD_URL.format(record_id), self.headers,
                                 {"document": self._document(fields, parts_before)}, "PUT")
        if error:
            self.errors.append("table.update " + error)
            return False
        self.written += 1
        return True

    def write(self, row, fields):
        """Create when there is no row yet, otherwise update in place."""
        if row:
            return self.update(row.get("$record_id"), fields,
                               parts_before=int(row.get("_total_parts") or 1))
        return self.create(fields)


def tier_value(row, count):
    """The number the tier ladder is measured against.

    TIER_BASIS = "cumulative" reads the lifetime log, so a tier only ever
    climbs. "per_post" reproduces the recipe, where the tier reflects this
    single post and therefore moves both ways.
    """
    if TIER_BASIS == "per_post":
        return count
    prior = sum(split_numbers((row or {}).get("total"))) if row else 0
    return int(prior) + int(count)

# ==========================================================================
# From merge_users/merge_users.py
# ==========================================================================


import argparse
import csv
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import time

SPOTTER_NS = globals()


class MergeError(Exception):
    """Something the person running this has to fix (a missing token, a Slack error)."""

# A column nothing uses: empty in every row of the table and named by no PYVM step.
MARKER_COLUMN = "data_type"
MARKER_UUID = "df7b78a3-1157-465d-9f9f-b695e2e95f2e"
MARKER_PREFIX = "merged_into:"      # an old row, now inactive
MOVED_PREFIX = "moved_from:"        # an event row that was moved to the new id in place
TABLE_SCHEMA_URL = "https://app.workato.com/api/data_tables/{}"

# Used only if the live schema cannot be read (every column is normally learnt from it).
EXTRA_COLUMNS = {
    MARKER_COLUMN: (MARKER_UUID, "string"),
    "status": ("863a9d40-87a7-49ff-ba40-32858e62cd48", "string"),
    "member_name": ("bc214e7f-c007-4fd7-ac0e-6367b1e4098f", "string"),
    "created_at": ("d0b48b75-2fbf-44db-a36a-cc0a1e46036c", "date"),
    "week_key": ("e9659bdd-c36c-486b-a531-e7b5a38252f6", "string"),
    "slack_channel_id": ("7101072d-867b-4104-a1e4-ef6611adaaa9", "string"),
    "day": ("5cfe9bc1-cc32-4a5b-9cc6-4f6682cb7a4b", "string"),
    "source_ref": ("e530be4a-68dc-4e9a-ad1f-2dbb8af3abf1", "string"),
}
for _name, (_uuid, _kind) in EXTRA_COLUMNS.items():
    COLUMNS.setdefault(_name, _uuid)
    COLUMN_TYPES.setdefault(_name, _kind)

ROW_TYPE_KEYWORD = {a["row_type"]: key for key, a in ACTIVITIES.items()}
PROFILE_ROW = "plank_you_very_much_user"
SLACK_ID = re.compile(r"^[UW][A-Z0-9]{7,}$")
SLACK_API = "https://slack.com/api/"
REPLAY_TS = "merge"          # not a Slack timestamp: never equals a row's last_processed_ts

# --- what kind of row is it? -------------------------------------------------------------
ACTIVITY_TYPES = set(ROW_TYPE_KEYWORD) | {"gratitude_users"}
GAME_USER = re.compile(r"^(math_[a-z]+_((medium|hard|very_hard)_)?user|[a-z]+_memory_user)$")
EVENT_TYPES = {"weekly_accept", "tambola_game", "tambola_player", "tambola_win", "story_pick",
               "challenge", "event_member", "event_entry"}
# Where the person sits in a row. Everything else: `id`.
GROUP_PERSON = {"weekly_accept": ("group_id",), "story_pick": ("group_id",),
                "tambola_game": ("group_id",), "tambola_player": ("group_id",),
                "tambola_win": ("group_id",), "challenge": ("id", "group_id")}
# Columns that name the person, as {column: when the person is in this column}.
NAME_COLUMNS = {"id": ("name",), "group_id": ("member_name",)}
GROUP_NAME_TYPES = ("weekly_accept", "story_pick")      # their `name` is the person in group_id too
STATE, EVENT, SESSION, PROFILE, OTHER = "state", "event", "session", "profile", "other"


def kind_of(row_type):
    """activity | game | profile | session | event | other."""
    row_type = str(row_type or "")
    if row_type in ACTIVITY_TYPES:
        return "activity"
    if GAME_USER.match(row_type):
        return "game"
    if row_type == PROFILE_ROW:
        return PROFILE
    if row_type.endswith("_session"):
        return SESSION
    if row_type.endswith("_daily") or row_type in EVENT_TYPES:
        return EVENT
    return OTHER


# Rows that carry a slack_channel_id belong to the workspace or channel they were written in; an
# id there can be a person's id in ANOTHER workspace, and that one is still live. When set (by
# --row-channel), only rows with no channel or one of these are looked at.
ROW_CHANNELS = set()


def in_scope(row):
    channel = str(row.get("slack_channel_id") or "")
    return not ROW_CHANNELS or not channel or channel in ROW_CHANNELS


def person_columns(row_type):
    return GROUP_PERSON.get(row_type, ("id",))


def belongs(row, uid):
    """Is this row one of `uid`'s?"""
    return any(row.get(col) == uid for col in person_columns(row.get("row_type")))


def load_schema(token, table_id, notes):
    """Every column of the table, by name, from the live schema (read only). Anything not
    already known to spotter.py is added to its column map, so a copy loses nothing. A failure
    is noted, not fatal: the columns Spotter knows are enough for its own rows."""
    request = urllib.request.Request(TABLE_SCHEMA_URL.format(table_id), headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            schema = json.loads(response.read().decode("utf-8"))["data"]["schema"]
    except Exception as error:                                   # noqa: BLE001
        notes.append("could not read the table schema ({}): only the columns Spotter knows are copied".format(
            type(error).__name__))
        return 0
    for field in schema:
        if field.get("multivalue"):
            continue
        COLUMNS.setdefault(field["name"], field["field_id"])
        kind = field.get("type")
        COLUMN_TYPES.setdefault(field["name"], kind if kind in ("integer", "number", "boolean", "date") else "string")
    return len(schema)


# --------------------------------------------------------------------------
# Names and members
# --------------------------------------------------------------------------

def normalize_name(text):
    """'İdil  Hanhan' -> 'idil hanhan': no accents, no capitals, one space between words."""
    text = str(text or "").replace("İ", "i").replace("ı", "i")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().split())


def member_from(raw):
    """One member as {"id", "name", "names", "active"} from a Slack user object or a plain
    {"id", "name"} entry. None when it has no usable id or name (a bot, an empty line)."""
    if not isinstance(raw, dict):
        return None
    profile = raw.get("profile") or {}
    uid = str(raw.get("id") or raw.get("user_id") or "").strip()
    names = [profile.get("real_name"), raw.get("real_name"), raw.get("name"),
             profile.get("display_name"), raw.get("display_name")]
    names = [n for n in names if n and str(n).strip()]
    if not SLACK_ID.match(uid) or not names or raw.get("is_bot") or uid == "USLACKBOT":
        return None
    # The first name is the one Spotter itself saves (real_name over display_name).
    return {"id": uid, "name": str(names[0]).strip(),
            "names": {normalize_name(n) for n in names},
            "active": not raw.get("deleted"),
            "email": str(profile.get("email") or raw.get("email") or "").strip().lower(),
            "photo": photo_of(profile or raw)}


def photo_of(profile):
    """The person's own small profile photo, or '' (Slack's grey stand-in, or anything an email
    should not carry), by the same rule the monthly summary applies when it saves a profile."""
    url = str(profile.get("image_72") or profile.get("image_48") or profile.get("photo") or "").strip()
    stand_in = profile.get("is_custom_image") is False or \
        (profile.get("is_custom_image") is None and ("gravatar.com" in url or "/img/avatars/" in url))
    if stand_in or not url.startswith("https://") or len(url) > 500 or re.search(r'["<>\s]', url):
        return ""
    return url


def members_from_raw(raw):
    """Members from a parsed JSON value: a list, or Slack's {"members": [...]}."""
    raw = raw.get("members", raw) if isinstance(raw, dict) else raw
    return [m for m in (member_from(r) for r in raw) if m]


def load_members_file(path):
    """JSON (a list, or Slack's {"members": [...]}) or CSV with an id column and a name column
    (name, real_name or display_name). A row marked deleted/inactive is not a current member."""
    with open(path, encoding="utf-8-sig") as handle:
        text = handle.read()
    if path.lower().endswith(".csv"):
        raw = list(csv.DictReader(text.splitlines()))
        for row in raw:
            if str(row.get("deleted") or row.get("inactive") or "").strip().lower() in ("1", "true", "yes"):
                row["deleted"] = True
        return members_from_raw(raw)
    return members_from_raw(json.loads(text))


def slack_get(token, method, params):
    url = SLACK_API + method + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not body.get("ok"):
        raise MergeError("Slack {} failed: {}".format(method, body.get("error")))
    return body


def load_members_slack(token, channel=""):
    """Every workspace member from users.list (needs the users:read scope). With `channel`,
    only those in that channel (conversations.members) count as current; the rest are still
    read, as inactive, so an old account is recognised as old."""
    members, cursor = [], ""
    while True:
        body = slack_get(token, "users.list", {"limit": 500, "cursor": cursor})
        members += [m for m in (member_from(u) for u in body.get("members", [])) if m]
        cursor = (body.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    if channel:
        inside, cursor = set(), ""
        while True:
            body = slack_get(token, "conversations.members",
                             {"channel": channel, "limit": 500, "cursor": cursor})
            inside.update(body.get("members", []))
            cursor = (body.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                break
        for m in members:
            m["active"] = m["active"] and m["id"] in inside
    return members


# --------------------------------------------------------------------------
# Who is old and who is new
# --------------------------------------------------------------------------

def is_marked(row):
    return str(row.get(MARKER_COLUMN) or "").startswith(MARKER_PREFIX)


def person_ids(row):
    """[(slack id, name)] for the people a row belongs to."""
    out = []
    kind = row.get("row_type")
    for col in person_columns(kind):
        uid = str(row.get(col) or "")
        if SLACK_ID.match(uid) and in_scope(row):
            names = [row.get(c) for c in NAME_COLUMNS[col]] if col in NAME_COLUMNS else []
            if col == "group_id" and kind in GROUP_NAME_TYPES:
                names.append(row.get("name"))
            name = next((n for n in names if n), "")
            out.append((uid, name))
    return out


def find_pairs(rows, members):
    """(pairs, skipped). A pair is {"name", "new_id", "old_ids", "old_in_slack"}; skipped is
    [(reason, text)]. Any kind of row can name a person; a row already marked inactive does not.
    """
    current = [m for m in members if m["active"]]
    current_ids = {m["id"] for m in current}
    known_ids = {m["id"] for m in members}

    by_name = {}
    for m in current:
        for n in m["names"]:
            by_name.setdefault(n, set()).add(m["id"])

    seen = {}                                   # table id -> normalized names it was saved under
    for row in rows:
        if is_marked(row):
            continue
        for uid, name in person_ids(row):
            name = normalize_name(name)
            if name:
                seen.setdefault(uid, set()).add(name)

    pairs, skipped = [], []
    old_for = {}
    for uid, names in sorted(seen.items()):
        if uid in current_ids:
            continue
        owners = set()
        for n in names:
            owners |= by_name.get(n, set())
        if len(owners) == 1:
            old_for.setdefault(next(iter(owners)), []).append(uid)
        elif len(owners) > 1:
            skipped.append(("name shared by {} current members".format(len(owners)),
                            "{} ({})".format(sorted(names)[0], uid)))
    by_id = {m["id"]: m for m in current}
    for new_id, olds in sorted(old_for.items(), key=lambda kv: by_id[kv[0]]["name"]):
        pairs.append({"name": by_id[new_id]["name"], "new_id": new_id, "old_ids": sorted(olds),
                      "old_in_slack": [o in known_ids for o in sorted(olds)]})
    return pairs, skipped


# --------------------------------------------------------------------------
# Merging two activity rows (pure)
# --------------------------------------------------------------------------

def join_list(*parts):
    return ",".join(p for p in (str(x or "").strip(",").strip() for x in parts) if p)


def date_union(*blobs):
    days = set()
    for blob in blobs:
        days.update(d for d in split_dates(blob))
    return sorted(days)[-HEATMAP_KEEP_DAYS:]


def merge_content(old_raw, new_raw, old_total=0, old_games=0):
    """The `content` of the merged row, or None when either side holds something that is not a
    json object (then the new row's own text is kept and the caller warns).

    Goals taken on under the new id were measured against the new row's small figures (`base`);
    the merged row starts with the old ones, so each base moves up by what the old row held:
    an activity goal by the old running total, a "plays" game goal by the old games played, a
    "score" goal not at all. The same weekly post on both sides keeps the old (the first
    answer). iMath's "pts" (every correct answer ever) adds up.
    """
    old_doc, new_doc = weekly_document(old_raw), weekly_document(new_raw)
    if old_doc is None or new_doc is None:
        return None
    entries = {}
    for entry in weekly_entries(json.dumps({WEEKLY_KEY: new_doc.get(WEEKLY_KEY) or []})):
        moved = dict(entry)
        kind = moved.get("kind")
        if kind == "plays":
            moved["base"] = int(moved["base"]) + int(old_games)
        elif kind != "score":
            moved["base"] = int(moved["base"]) + int(old_total)
        entries[moved["post"]] = moved
    for entry in weekly_entries(json.dumps({WEEKLY_KEY: old_doc.get(WEEKLY_KEY) or []})):
        entries[entry["post"]] = entry
    ordered = sorted(entries.values(), key=lambda e: (e["from"], e["post"]))

    document = dict(new_doc)
    document.update(old_doc)
    document[WEEKLY_KEY] = ordered[-WEEKLY_KEEP:]
    accepted_o, cleared_o = weekly_counts(old_raw)
    accepted_n, cleared_n = weekly_counts(new_raw)
    if accepted_o + accepted_n or cleared_o + cleared_n:
        document[WEEKLY_COUNTS_KEY] = {"accepted": accepted_o + accepted_n,
                                               "cleared": cleared_o + cleared_n}
    if "pts" in old_doc or "pts" in new_doc:
        document["pts"] = as_int(old_doc.get("pts")) + as_int(new_doc.get("pts"))
    if not document.get(WEEKLY_KEY):
        document.pop(WEEKLY_KEY, None)
    return json.dumps(document, separators=(",", ":")) if document else ""


def replay_streak(base, other, keyword):
    """The streak after the days of `other` that `base` does not have are played onto `base`,
    through Spotter's own classify() and next_row(), so a gap, a weekend or a freeze credit is
    judged exactly as it would have been for one person. Returns the streak columns."""
    working = {k: base.get(k) for k in ("heatmap_dates", "updated_at", "current_streak",
                                        "longest_streak", "freeze_credits", "daily_post_count",
                                        "plank_tier", "total", "current_value", "total_planks",
                                        "week_count", "personal_best_single_set", "plank_duration",
                                        "direct_grant_count", "max_of_this_set", "golden_dates",
                                        "last_golden_date", "last_processed_ts")}
    have = set(split_dates(base.get("heatmap_dates")))
    days = sorted(d for d in (as_date(x) for x in split_dates(other.get("heatmap_dates")))
                  if d and d.isoformat() not in have)
    tier = base.get("plank_tier") or ""
    ctx = {"keyword": keyword, "row_type": base.get("row_type"), "user_id": "", "user_name": "",
           "count": 0, "max_of_this_set": 0, "new_tier": tier, "message_ts": REPLAY_TS, "source": ""}
    for day in days:
        event = classify(working, 0, REPLAY_TS, day, tier)
        step = dict(ctx)
        step["today"] = day
        written = next_row(working, event, step)
        working.update({k: written[k] for k in ("heatmap_dates", "updated_at", "current_streak",
                                                "longest_streak", "freeze_credits", "daily_post_count")
                        if k in written})
        working["last_processed_ts"] = ""
    return {k: working.get(k) for k in ("current_streak", "longest_streak", "updated_at",
                                        "freeze_credits", "daily_post_count")}


def as_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def merge_rows(old, new, keyword):
    """The columns of the NEW row to write so that it holds both histories.

    The earlier row (by last update) is the base the other is played onto; the later row
    supplies "today" figures (current_value, max_of_this_set, daily_post_count). Returns
    (fields, warnings). `fields` holds only columns that change.
    """
    warnings = []
    old_last, new_last = as_date(old.get("updated_at")), as_date(new.get("updated_at"))
    old_first = as_date(old.get("first_seen")) or old_last
    new_first = as_date(new.get("first_seen")) or new_last
    old_when, new_when = old_last or old_first, new_last or new_first
    old_is_earlier = old_when is None or new_when is None or old_when <= new_when
    base, other = (old, new) if old_is_earlier else (new, old)

    old_lists_first = old_first is None or new_first is None or old_first <= new_first
    sessions_first, sessions_second = (old, new) if old_lists_first else (new, old)
    total_text = join_list(sessions_first.get("total"), sessions_second.get("total"))

    streak = replay_streak(base, other, keyword)
    longest = max(as_int(old.get("longest_streak")), as_int(new.get("longest_streak")),
                  as_int(streak.get("longest_streak")))
    dates = [d for d in (old_first, new_first) if d]
    updates = [d for d in (old_last, new_last, as_date(streak.get("updated_at"))) if d]
    golden = date_union(old.get("golden_dates"), new.get("golden_dates"))
    golden_last = [d for d in (as_date(old.get("last_golden_date")),
                               as_date(new.get("last_golden_date"))) if d]

    sessions = split_numbers(total_text)
    last_count = int(sessions[-1]) if sessions else 0
    prior_text = ",".join(str(tidy(x)) for x in sessions[:-1])
    tier = tier_for(keyword, tier_value({"total": prior_text}, last_count))

    credits = as_int(old.get("freeze_credits"))
    if tier != RENAMED_TIERS.get(str(old.get("plank_tier") or ""), str(old.get("plank_tier") or "")):
        credits = 1                      # a tier change grants one, as Spotter does

    old_sum = int(sum(split_numbers(old.get("total"))))
    weekly = merge_content(old.get("content"), new.get("content"), old_sum, 0)
    if weekly is None:
        warnings.append("weekly goals column is not json on one side: the new row's was kept")

    fields = {
        "total": total_text,
        "heatmap_dates": ",".join(date_union(old.get("heatmap_dates"), new.get("heatmap_dates"))),
        "direct_grant_count": as_int(old.get("direct_grant_count")) + as_int(new.get("direct_grant_count")),
        "total_planks": as_int(old.get("total_planks")) + as_int(new.get("total_planks")),
        "week_count": as_int(old.get("week_count")) + as_int(new.get("week_count")),
        "personal_best_single_set": max(as_int(old.get("personal_best_single_set")),
                                        as_int(new.get("personal_best_single_set"))),
        "plank_duration": max(as_int(old.get("plank_duration")), as_int(new.get("plank_duration"))),
        "plank_tier": tier,
        "freeze_credits": credits,
        "current_streak": as_int(streak.get("current_streak")),
        "longest_streak": longest,
        "daily_post_count": as_int(streak.get("daily_post_count")) or as_int(other.get("daily_post_count")),
        "leaderboard_optout": bool(old.get("leaderboard_optout") or new.get("leaderboard_optout")),
        "is_private": bool(old.get("is_private") or new.get("is_private")),
    }
    if dates:
        fields["first_seen"] = min(dates).isoformat()
    if updates:
        fields["updated_at"] = max(updates).isoformat()
    if golden:
        fields["golden_dates"] = ",".join(golden)
    if golden_last:
        fields["last_golden_date"] = max(golden_last).isoformat()
    if weekly is not None and weekly:
        fields["content"] = weekly
    return fields, warnings


def merge_game_rows(old, new):
    """The columns of the NEW game row (iMath, iMemory, iMatch) to write so it holds both.

    A game row keeps the best score (higher wins, then the lower time), the time of that run
    (`total`, seconds as text), the games played (`total_planks`) and the last score
    (`current_value`). Returns (fields, warnings).
    """
    warnings = []

    def run(row):
        score = as_int(row.get("personal_best_single_set"))
        try:
            secs = float(row.get("total") or 0)
        except (TypeError, ValueError):
            secs = 0.0
        return score, secs

    (old_score, old_secs), (new_score, new_secs) = run(old), run(new)
    new_is_better = new_score > old_score or (new_score == old_score and new_score > 0
                                              and 0 < new_secs < old_secs)
    best_score, best_secs = (new_score, new_secs) if new_is_better or not old_score else (old_score, old_secs)
    if not new_score and old_score:
        best_score, best_secs = old_score, old_secs

    old_last, new_last = as_date(old.get("updated_at")), as_date(new.get("updated_at"))
    old_when, new_when = old_last or as_date(old.get("first_seen")), new_last or as_date(new.get("first_seen"))
    newer = new if (old_when is None or new_when is None or new_when >= old_when) else old
    firsts = [d for d in (as_date(old.get("first_seen")), as_date(new.get("first_seen"))) if d]
    lasts = [d for d in (old_last, new_last) if d]

    old_games = as_int(old.get("total_planks"))
    content = merge_content(old.get("content"), new.get("content"), 0, old_games)
    if content is None:
        warnings.append("content column is not json on one side: the new row's was kept")
    fields = {
        "personal_best_single_set": best_score,
        "total": "{:.1f}".format(best_secs),
        "total_planks": old_games + as_int(new.get("total_planks")),
        "current_value": str(newer.get("current_value") if newer.get("current_value") not in (None, "") else ""),
        "leaderboard_optout": bool(old.get("leaderboard_optout") or new.get("leaderboard_optout")),
    }
    if firsts:
        fields["first_seen"] = min(firsts).isoformat()
    if lasts:
        fields["updated_at"] = max(lasts).isoformat()
    if content:
        fields["content"] = content
    return fields, warnings


def raw_total(row):
    """The `total` column as stored. The table reader joins `total` with the columns Spotter
    spreads a long session list over (plank_photo, current_weight, ...); on a row where those
    columns hold something else (a photo, a weight list) that join is wrong, so it is undone."""
    total = str(row.get("total") or "")
    if kind_of(row.get("row_type")) in ("activity", "game"):
        return total
    extra = ",".join(str(row.get(c) or "") for c in TOTAL_COLUMNS[1:] if str(row.get(c) or "").strip())
    if extra and total.endswith("," + extra):
        return total[:-len(extra) - 1]
    return total


def copy_fields(old, new_id, new_name, old_id):
    """A copy of an old row for the new id: every column it holds, id and name replaced, and
    the old id replaced by the new one inside record_key."""
    kind = old.get("row_type")
    overflow = set(TOTAL_COLUMNS[1:])          # the rest of the session list: part of `total`
    fields = {}
    for column in COLUMNS:
        value = old.get(column)
        if column in (MARKER_COLUMN, "total") or value in (None, "") or isinstance(value, list):
            continue
        if column in overflow and kind_of(kind) in ("activity", "game"):
            continue
        fields[column] = value
    if old.get("total") not in (None, ""):
        fields["total"] = raw_total(old)
    if old.get("leaderboard_optout") is not None:
        fields["leaderboard_optout"] = bool(old.get("leaderboard_optout"))
    fields["record_key"] = str(old.get("record_key") or "").replace(old_id, new_id)
    fields["id"] = new_id
    if old.get("name"):
        fields["name"] = new_name
    return fields


def move_fields(row, old_id, new_id, new_name):
    """The columns of an event row that change when it moves, in place, to the new id."""
    fields = {}
    for column in person_columns(row.get("row_type")):
        if row.get(column) == old_id:
            fields[column] = new_id
            for name_column in NAME_COLUMNS.get(column, ()):
                if row.get(name_column):
                    fields[name_column] = new_name
            if column == "group_id" and row.get("row_type") in GROUP_NAME_TYPES and row.get("name"):
                fields["name"] = new_name
    if old_id in str(row.get("record_key") or ""):
        fields["record_key"] = str(row["record_key"]).replace(old_id, new_id)
    if old_id in str(row.get("content") or ""):
        fields["content"] = str(row["content"]).replace(old_id, new_id)
    fields[MARKER_COLUMN] = MOVED_PREFIX + old_id
    return fields


# --------------------------------------------------------------------------
# The plan for one person
# --------------------------------------------------------------------------

def plan_person(pair, old_id, rows_by_old, rows_by_new):
    """What to do for one old id -> new id: (steps, left_alone, warnings).

    A step is {"do": merge | copy | move | mark | manual, "kind", "type", "old": row,
    "new": row | None, "fields": {...}, "note"}. Order: state rows first, then moves, then marks.
    """
    steps, warnings = [], []
    new_id, new_name = pair["new_id"], pair["name"]
    new_rows = [r for r in rows_by_new if belongs(r, new_id)]
    new_keys = {r.get("record_key") for r in rows_by_new}

    def new_row_of(row_type):
        return next((r for r in new_rows if r.get("row_type") == row_type and r.get("id") == new_id), None)

    def count(row):
        return len(split_numbers(row.get("total")))

    for old in rows_by_old:
        if is_marked(old) or not belongs(old, old_id) or not in_scope(old):
            continue
        row_type = old.get("row_type")
        kind = kind_of(row_type)
        base = {"type": row_type, "kind": kind, "old": old, "new": None, "fields": {}, "note": ""}
        if kind == "activity":
            new = new_row_of(row_type)
            if new is None:
                steps.append(dict(base, do="copy", fields=copy_fields(old, new_id, new_name, old_id),
                                  note="{} sessions".format(count(old))))
            else:
                fields, warn = merge_rows(old, new, ROW_TYPE_KEYWORD.get(row_type))
                warnings += ["{}: {}".format(row_type, w) for w in warn]
                steps.append(dict(base, do="merge", new=new, fields=fields,
                                  note="{} + {} sessions -> {}".format(count(old), count(new), count(fields))))
        elif kind == "game":
            new = new_row_of(row_type)
            if new is None:
                steps.append(dict(base, do="copy", fields=copy_fields(old, new_id, new_name, old_id),
                                  note="{} games".format(as_int(old.get("total_planks")))))
            else:
                fields, warn = merge_game_rows(old, new)
                warnings += ["{}: {}".format(row_type, w) for w in warn]
                steps.append(dict(base, do="merge", new=new, fields=fields,
                                  note="{} + {} games, best {}".format(
                                      as_int(old.get("total_planks")), as_int(new.get("total_planks")),
                                      fields["personal_best_single_set"])))
        elif kind == SESSION:
            steps.append(dict(base, do="mark", note="throw-away game state"))
        elif kind == EVENT:
            moved = move_fields(old, old_id, new_id, new_name)
            target = moved.get("record_key", old.get("record_key"))
            if target != old.get("record_key") and target in new_keys:
                steps.append(dict(base, do="mark", note="the new id already has it: kept the new one"))
            else:
                steps.append(dict(base, do="move", fields=moved, note=str(old.get("week_key") or old.get("day") or old.get("grant_type") or "")))
        elif kind == PROFILE:
            # Not copied: it holds the OLD email, and the monthly summary asks Slack only about
            # people with no profile row, so a copy would keep that address for good. With none,
            # it asks Slack about the new id and saves what Slack says now.
            steps.append(dict(base, do="mark", note="not copied: the monthly summary asks Slack again for the new id"))
        else:                                    # any row type this script does not know
            new = new_row_of(row_type)
            if new is None and len(raw_total(old)) > COLUMN_CHUNK:
                steps.append(dict(base, do="manual", note="its text is too long to copy safely"))
            elif new is None:
                steps.append(dict(base, do="copy", fields=copy_fields(old, new_id, new_name, old_id),
                                  note="copied as it is"))
            else:
                steps.append(dict(base, do="manual", note="both ids have one and this row type has no merge rule"))
    order = {"merge": 0, "copy": 0, "move": 1, "mark": 2, "manual": 3}
    steps.sort(key=lambda step: order[step["do"]])
    return steps, warnings


def other_mentions(rows, old_id, handled_ids):
    """Rows that merely MENTION the old id somewhere (leaderboard snapshots, story packs):
    {row_type: count}. They are rebuilt by their own steps and are not changed here."""
    found = {}
    for row in rows:
        if row.get("$record_id") in handled_ids:
            continue
        if any(isinstance(v, str) and old_id in v for k, v in row.items() if not k.startswith("$")):
            found[row.get("row_type")] = found.get(row.get("row_type"), 0) + 1
    return found


def mark_fields(new_id, state):
    fields = {MARKER_COLUMN: MARKER_PREFIX + new_id}
    if state:
        fields["leaderboard_optout"] = True      # what every board and summary already skips
    return fields


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------

# What finding people needs: nothing heavy, so the whole table reads in a few pages.
DISCOVERY_COLUMNS = ["record_key", "row_type", "id", "group_id", "name", "member_name",
                     "slack_channel_id", MARKER_COLUMN]


class MergeTable(Table):
    """Table plus the one thing Spotter never needs: removing a row (undo only)."""

    def delete(self, record_id):
        body, error = _send_json(TABLE_RECORD_URL.format(record_id), self.headers, {}, "DELETE")
        if error:
            self.errors.append("table.delete " + error)
            return False
        return True


def point_at_table(table_id):
    """Aim spotter's table code at another table (the production one, say)."""
    base = "https://data-tables.workato.com/api/v1/tables/{}".format(table_id)
    SPOTTER_NS["TABLE_ID"] = table_id
    SPOTTER_NS["TABLE_QUERY_URL"] = base + "/query"
    SPOTTER_NS["TABLE_RECORDS_URL"] = base + "/records"
    SPOTTER_NS["TABLE_RECORD_URL"] = base + "/records/{}"


def read_person_rows(table, uid):
    """Every row that carries `uid` as id or group_id (read fresh, all columns)."""
    rows = table.query({"id": {"$eq": uid}}, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the rows of " + uid)
    more = table.query({"group_id": {"$eq": uid}}, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the rows of " + uid)
    seen = {r["$record_id"] for r in rows}
    return rows + [r for r in more if r["$record_id"] not in seen]


# Row types of the Workato governance reports that share the table: no Slack people in them, and
# they are most of its rows. Leaving them out takes the read from ~13 pages to ~4 (a page is 200
# rows and 3-4 seconds), which matters in a step that is stopped at 90 seconds.
NOISE_ROW_TYPES = ("workato_recipe", "recipe_security", "workato_projects", "member", "puzzle_member",
                   "puzzle_thread", "puzzle_round", "puzzle_game", "puzzle_team", "group_member",
                   "group_project_grant", "project_role", "environment_role", "user_group")


def read_everything(table, select=None, skip=()):
    where = {"$and": [{"row_type": {"$ne": t}} for t in skip]} if skip else {"row_type": {"$ne": "zz_none"}}
    rows = table.query(where, select=select, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the table: " + "; ".join(table.errors[-2:]))
    return rows


def plan_light(pair, old_id, rows):
    """The same decisions as plan_person, made from the slim discovery rows alone (no extra
    reads), for a dry run over many people. Merge figures are not worked out."""
    new_id = pair["new_id"]
    have = {(r.get("row_type")) for r in rows if r.get("id") == new_id}
    keys = {r.get("record_key") for r in rows if belongs(r, new_id)}
    steps = []
    for old in rows:
        if is_marked(old) or not belongs(old, old_id) or not in_scope(old):
            continue
        row_type, kind = old.get("row_type"), kind_of(old.get("row_type"))
        step = {"type": row_type, "kind": kind, "old": old, "new": None, "fields": {}, "note": ""}
        if kind in ("activity", "game"):
            step["do"] = "merge" if row_type in have else "copy"
        elif kind in (SESSION, PROFILE):
            step["do"] = "mark"
        elif kind == EVENT:
            target = str(old.get("record_key") or "").replace(old_id, new_id)
            step["do"] = "mark" if target != old.get("record_key") and target in keys else "move"
        elif row_type not in have:
            step["do"] = "copy"
        else:
            step["do"] = "manual"
        steps.append(step)
    order = {"merge": 0, "copy": 0, "move": 1, "mark": 2, "manual": 3}
    steps.sort(key=lambda step: order[step["do"]])
    return steps


def undo_for(step, new_id, parts_after=1):
    """What puts a step back: a restore of the columns it changed, or the removal of a row it
    made. Built from the rows as they were read, before the write."""
    do = step["do"]
    if do == "copy":
        return {"op": "delete", "row_type": step["type"], "record_key": step["fields"].get("record_key")}
    row = step["new"] if do == "merge" else step["old"]
    columns = list(step["fields"]) if do in ("merge", "move") else [MARKER_COLUMN, "leaderboard_optout"]
    parts = max(int(row.get("_total_parts") or 1), parts_after)
    return {"op": "update", "row_type": step["type"], "record_id": row["$record_id"],
            "restore": {c: row.get(c) for c in columns}, "parts": parts}


def apply_person(table, pair, old_id, steps, undo, deadline=None, backup=None):
    """Write one person. For each step the new row is written before the old one is marked, and
    the clock is looked at only BETWEEN steps, so a step is never left half done.

    Returns (errors, paused, done): errors empty on success; paused is True when the deadline
    came first (run it again, it carries on); done is the steps that were completed.
    """
    touched = [s["old"] for s in steps] + [s["new"] for s in steps if s["new"]]
    if backup and touched:
        backup(pair, old_id, touched)
    new_id = pair["new_id"]
    done = []
    for step in steps:
        if step["do"] == "manual":
            continue
        if deadline and time.time() > deadline:
            return [], True, done
        old_row, do = step["old"], step["do"]
        state = step["kind"] in ("activity", "game", "other")
        parts_after = len(split_sessions(step["fields"].get("total"))[0]) if "total" in step["fields"] else 1
        op = undo_for(step, new_id, parts_after) if do != "mark" else None
        if do == "merge":
            ok = table.update(step["new"]["$record_id"], dict(step["fields"]),
                              parts_before=int(step["new"].get("_total_parts") or 1))
        elif do == "copy":
            ok = table.create(dict(step["fields"]))
        elif do == "move":
            ok = table.update(old_row["$record_id"], dict(step["fields"]),
                              parts_before=int(old_row.get("_total_parts") or 1))
        else:
            ok = True
        if not ok:
            return ["{} {}: write failed ({})".format(step["type"], do, table.errors[-1:])], False, done
        if op:
            undo.append(op)
        if do in ("merge", "copy", "mark"):
            mark_op = {"op": "update", "row_type": step["type"], "record_id": old_row["$record_id"],
                       "restore": {MARKER_COLUMN: old_row.get(MARKER_COLUMN),
                                   "leaderboard_optout": old_row.get("leaderboard_optout")},
                       "parts": 1}
            if not table.update(old_row["$record_id"], mark_fields(new_id, state and do != "mark"),
                                parts_before=int(old_row.get("_total_parts") or 1)):
                return ["{}: new row saved but the old row could NOT be marked ({}). Mark it by hand "
                        "({} = {}{}) before running again, or it will be merged twice.".format(
                            step["type"], table.errors[-1:], MARKER_COLUMN, MARKER_PREFIX, new_id)], False, done
            undo.append(mark_op)
        done.append(step)
    return [], False, done


def run_undo(table, ops, deadline=None):
    """Put back what an earlier run did, newest first. Returns (done, left): `left` are the ops
    not reached (deadline) or that failed; feed them back in to carry on."""
    left = list(ops)
    done = 0
    while left:
        if deadline and time.time() > deadline:
            break
        op = left[-1]
        if op.get("op") == "delete":
            found = table.query({"record_key": {"$eq": op.get("record_key")}}, limit=5)
            if table.read_failed:
                break
            ok = all(table.delete(r["$record_id"]) for r in found if r.get("row_type") == op.get("row_type"))
        else:
            ok = table.update(op["record_id"], dict(op.get("restore") or {}), parts_before=int(op.get("parts") or 1))
        if not ok:
            break
        left.pop()
        done += 1
    return done, left


# --------------------------------------------------------------------------
# Emails: one saved profile row per person, kept right
# --------------------------------------------------------------------------
#
# OPT-IN (sync_emails = yes). Spotter itself saves each person's email on the row they log (its
# `save_email` switch); this is something else: the MONTHLY SUMMARY's own saved profile rows.
#
# The monthly summary keeps each person's Slack name, email and photo in a row of the table
# (row_type plank_you_very_much_user; id, name, total = the email, plank_photo, updated_at) and
# asks Slack only about people with no row. It never refreshes one, so an address that changed
# (the merge moved people from udemy.com to coursera) stays wrong until the row is deleted.
# This brings every current member's row in line with what Slack says now.

PROFILE_SELECT = ["record_key", "row_type", "id", "name", "total", "plank_photo", "updated_at", MARKER_COLUMN]


def plan_emails(table, members, only="", today=""):
    """The profile-row changes that make the table agree with Slack: [{"do": create | update,
    "name", "was", "email", "fields", "row"}], plus {"unchanged": n, "missing": n}."""
    rows = table.query({"row_type": {"$eq": PROFILE_ROW}}, select=PROFILE_SELECT, limit=200, every=True)
    if table.read_failed:
        raise MergeError("could not read the saved profiles")
    saved = {}
    for row in rows:
        if not is_marked(row) and row.get("id"):
            saved.setdefault(row["id"], row)
    changes, unchanged, missing = [], 0, 0
    for member in members:
        if not member["active"] or (only and normalize_name(member["name"]) != normalize_name(only)):
            continue
        email = member.get("email") or ""
        if not email:
            missing += 1
            continue
        row = saved.get(member["id"])
        if row is None:
            fields = {"record_key": "{}_{}".format(PROFILE_ROW, member["id"]), "row_type": PROFILE_ROW,
                      "id": member["id"], "name": member["name"], "total": email, "updated_at": today}
            if member.get("photo"):
                fields["plank_photo"] = member["photo"]
            changes.append({"do": "create", "name": member["name"], "was": "", "email": email, "fields": fields, "row": None})
            continue
        was = raw_total(row).strip().lower()
        if was == email:
            unchanged += 1
            continue
        fields = {"total": email, "updated_at": today}
        if member.get("photo") and not str(row.get("plank_photo") or "").strip():
            fields["plank_photo"] = member["photo"]
        changes.append({"do": "update", "name": member["name"], "was": was, "email": email, "fields": fields, "row": row})
    return changes, {"unchanged": unchanged, "missing": missing}


def apply_emails(table, changes, undo, deadline=None):
    """Write the profile changes, one call each. Returns (done, errors); done is how many were
    written, and fewer than len(changes) with no error means the deadline came first."""
    done = 0
    for change in changes:
        if deadline and time.time() > deadline:
            break
        row = change["row"]
        if change["do"] == "create":
            ok = table.create(dict(change["fields"]))
            op = {"op": "delete", "row_type": PROFILE_ROW, "record_key": change["fields"]["record_key"]}
        else:
            # parts_before=1: the reader joins the email and the photo column into one text, and
            # asking the writer to clear "the rest" would wipe the photo.
            ok = table.update(row["$record_id"], dict(change["fields"]), parts_before=1)
            op = {"op": "update", "row_type": PROFILE_ROW, "record_id": row["$record_id"], "parts": 1,
                  "restore": {c: (raw_total(row) if c == "total" else row.get(c)) for c in change["fields"]}}
        if not ok:
            return done, ["profile {} for {}: write failed ({})".format(change["do"], change["name"], table.errors[-1:])]
        undo.append(op)
        done += 1
    return done, []


# --------------------------------------------------------------------------
# One run: find the people, plan, and (with apply) write -- shared by the command line and Workato
# --------------------------------------------------------------------------

ORDER = ["merge", "copy", "move", "mark", "manual"]


def describe(pair, old_id, steps, mentions, warnings, detailed=True):
    lines = ["{}   {} -> {}".format(pair["name"], old_id, pair["new_id"])]
    groups = {}
    for s in steps:
        groups.setdefault((s["do"], s["type"]), []).append(s["note"])
    for (do, row_type), notes in sorted(groups.items(), key=lambda kv: (ORDER.index(kv[0][0]), kv[0][1])):
        shown = [n for n in notes if n]
        text = "; ".join(shown) if len(shown) <= 2 else "{} ... {}".format(shown[0], shown[-1])
        lines.append("    {:6s} {:28s} x{:<3d} {}".format(do, row_type, len(notes), text))
    channels = sorted({str(s["old"].get("slack_channel_id")) for s in steps if s["old"].get("slack_channel_id")})
    if channels:
        lines.append("    rows written in channel(s): " + ", ".join(channels))
    if not steps:
        lines.append("    (nothing to move)")
    if mentions:
        lines.append("    only mentioned in (left as they are): " + ", ".join(
            "{} x{}".format(k, v) for k, v in sorted(mentions.items())))
    for w in warnings:
        lines.append("    WARNING " + w)
    return lines


def run_merge(table, members, apply=False, only="", row_channels=(), deadline=None,
              scan_mentions=False, backup=None, skip_row_types=NOISE_ROW_TYPES,
              sync_emails=False, today=""):
    """Everything one run does. Returns a dict:

      lines      the per-person report            counts     {merge, copy, move, mark, manual}
      people     people with an old id           finished   people whose rows are all done
      remaining  names still to do (deadline)    skipped    [(reason, text)]
      failures   what stopped the run            undo       [op, ...] to put this run back
      notes      anything worth saying
    """
    ROW_CHANNELS.clear()
    ROW_CHANNELS.update(c for c in row_channels if c)
    rows = read_everything(table, None if scan_mentions else DISCOVERY_COLUMNS,
                           () if scan_mentions else tuple(skip_row_types))
    pairs, skipped = find_pairs(rows, members)
    if only:
        pairs = [p for p in pairs if normalize_name(p["name"]) == normalize_name(only)]
    result = {"lines": [], "counts": {k: 0 for k in ORDER}, "people": len(pairs), "finished": 0,
              "remaining": [], "skipped": skipped, "failures": [], "undo": [], "notes": [],
              "emails": {"create": 0, "update": 0, "unchanged": 0, "missing": 0, "left": 0}}
    detailed = apply or bool(only)           # full rows are read for each person only when they matter
    for index, pair in enumerate(pairs):
        if apply and deadline and time.time() > deadline:
            result["remaining"] = [p["name"] for p in pairs[index:]]
            break
        complete = True
        new_rows = read_person_rows(table, pair["new_id"]) if detailed else rows
        for old_id, known in zip(pair["old_ids"], pair["old_in_slack"]):
            if detailed:
                old_rows = read_person_rows(table, old_id)
                steps, warnings = plan_person(pair, old_id, old_rows, new_rows)
                mentions = other_mentions(rows, old_id, {r["$record_id"] for r in old_rows}) if scan_mentions else {}
            else:
                steps, warnings, mentions = plan_light(pair, old_id, rows), [], {}
            result["lines"] += describe(pair, old_id, steps, mentions, warnings, detailed)
            if not known:
                result["lines"].append("    note: the old id is not in the Slack list (matched on the name only)")
            if apply and steps:
                errors, paused, done = apply_person(table, pair, old_id, steps, result["undo"], deadline, backup)
                for s in done:
                    result["counts"][s["do"]] += 1
                result["counts"]["manual"] += sum(1 for s in steps if s["do"] == "manual")
                if errors:
                    result["failures"] = errors
                    result["lines"] += ["    FAILED " + e for e in errors]
                    result["remaining"] = [p["name"] for p in pairs[index:]]
                    return result
                if paused:
                    complete = False
                    result["lines"].append("    paused: out of time, run again to carry on")
                    break
                new_rows = read_person_rows(table, pair["new_id"])      # the next old id merges onto this
            else:
                for s in steps:
                    result["counts"][s["do"]] += 1
            result["lines"].append("")
        if apply and not complete:
            result["remaining"] = [p["name"] for p in pairs[index:]]
            break
        result["finished"] += 1
    if sync_emails and not result["remaining"] and not result["failures"]:
        email_stage(table, members, only, apply, deadline, result, today or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    return result


def email_stage(table, members, only, apply, deadline, result, today):
    """Bring the saved profile rows' emails in line with Slack (see plan_emails)."""
    changes, counts = plan_emails(table, members, only, today)
    stats = result["emails"]
    stats["unchanged"], stats["missing"] = counts["unchanged"], counts["missing"]
    if counts["missing"] and not counts["unchanged"] and not changes:
        result["notes"].append("Slack gave no email address for anyone: the token needs the users:read.email scope "
                               "(or members_json needs an email for each person)")
    done = len(changes)
    if apply:
        done, errors = apply_emails(table, changes, result["undo"], deadline)
        if errors:
            result["failures"] += errors
    for index, change in enumerate(changes):
        if apply and index >= done:
            stats["left"] += 1
            continue
        stats[change["do"]] += 1
    for change in changes:
        result["lines"].append("    email  {:6s} {}  {}{}".format(
            change["do"], change["name"], (change["was"] + " -> ") if change["was"] else "", change["email"]))


def summarize(result, apply):
    """The text a person reads first."""
    counts = result["counts"]
    out = ["{}: {} people have an old Slack id; {} {}.".format(
        "APPLIED" if apply else "DRY RUN, nothing was written", result["people"], result["finished"],
        "finished" if apply else "listed")]
    out.append("Rows {}: {} merged, {} copied, {} moved in place, {} marked inactive only, {} left for you (manual).".format(
        "written" if apply else "planned", counts["merge"], counts["copy"], counts["move"], counts["mark"], counts["manual"]))
    emails = result["emails"]
    if emails["create"] or emails["update"] or emails["unchanged"] or emails["missing"]:
        out.append("Emails {}: {} saved for the first time, {} changed to what Slack says now, {} already right{}.".format(
            "written" if apply else "planned", emails["create"], emails["update"], emails["unchanged"],
            ", {} with no address in Slack".format(emails["missing"]) if emails["missing"] else ""))
    if result["remaining"]:
        out.append("NOT FINISHED: {} still to do ({}). Run it again with the same inputs; it carries on.".format(
            len(result["remaining"]), ", ".join(result["remaining"][:8]) + (" ..." if len(result["remaining"]) > 8 else "")))
    elif emails["left"]:
        out.append("NOT FINISHED: {} email(s) still to write. Run it again with the same inputs; it carries on.".format(emails["left"]))
    if result["failures"]:
        out.append("STOPPED: " + " | ".join(result["failures"]))
    if counts["manual"]:
        out.append("MANUAL rows were not touched: both ids have a row of a type this script has no merge rule for.")
    if result["skipped"]:
        out.append("Skipped ({}): ".format(len(result["skipped"])) + "; ".join("{} ({})".format(t, r) for r, t in result["skipped"][:10]))
    if not apply and result["people"]:
        out.append("To write it, run again with apply = yes.")
    out += result["notes"]
    return "\n".join(out)


# --------------------------------------------------------------------------
# The Workato step
# --------------------------------------------------------------------------

DEFAULT_TIME_BUDGET = 65     # seconds: a Workato Python step is stopped at 90


def words(text):
    return [w for w in re.split(r"[,\s]+", str(text or "")) if w]


def main(input):
    """Args:
        input (dict): dictionary containing input field(s) supplied in the recipe step
    Returns:
        dict: dictionary with keys matching the output schema
    """
    started = time.time()
    inp = input if isinstance(input, dict) else {}
    result = {"ok": True, "error": "", "mode": "dry_run", "finished": False, "summary": "", "report": "",
              "people": 0, "people_finished": 0, "people_remaining": 0, "rows_merged": 0, "rows_copied": 0,
              "rows_moved": 0, "rows_marked": 0, "rows_manual": 0, "emails_created": 0, "emails_updated": 0,
              "emails_unchanged": 0, "emails_missing": 0, "emails_left": 0, "skipped": [], "undo_json": "",
              "notes": [], "seconds": 0}
    try:
        try:
            budget = max(20, min(80, int(str(inp.get("time_budget") or DEFAULT_TIME_BUDGET).strip())))
        except ValueError:
            budget = DEFAULT_TIME_BUDGET
        deadline = started + budget
        token = str(inp.get("workato_key") or "").strip()
        if not token:
            raise MergeError("workato_key is empty: it is the API token that can read and write the data table")
        table_id = str(inp.get("table_id") or "").strip() or SPOTTER_NS["TABLE_ID"]
        point_at_table(table_id)
        undo_text = str(inp.get("undo_json") or "").strip()
        apply = str(inp.get("apply") or "").strip().lower() in ("yes", "true", "1", "y", "apply")
        table = MergeTable(token)
        if undo_text:
            result["mode"] = "undo"
            ops = json.loads(undo_text)
            done, left = run_undo(table, ops, deadline)
            result["finished"] = not left
            result["undo_json"] = json.dumps(left, ensure_ascii=False, separators=(",", ":")) if left else ""
            result["summary"] = "UNDO: {} step(s) put back, {} left{}.{}".format(
                done, len(left), "" if not left else " Run it again with undo_json set to the undo_json output",
                " Errors: " + "; ".join(table.errors[-2:]) if table.errors else "")
            result["ok"] = not (left and table.errors)
            return finish(result, started)

        load_schema(token, table_id, result["notes"])
        if str(inp.get("members_json") or "").strip():
            members = members_from_raw(json.loads(inp["members_json"]))
        else:
            slack = str(inp.get("slack_token") or "").strip()
            if not slack:
                raise MergeError("give slack_token (needs users:read) or members_json")
            members = load_members_slack(slack, str(inp.get("channel") or "").strip())
        channel = str(inp.get("channel") or "").strip()
        row_channels = words(inp.get("row_channels")) or ([channel] if channel else [])
        if not row_channels:
            result["notes"].append("row_channels is empty: rows of EVERY channel are used, which can move an id that is "
                                   "still live in another workspace. Set channel or row_channels.")
        result["mode"] = "apply" if apply else "dry_run"
        skip = words(inp.get("skip_row_types"))
        skip = () if skip == ["none"] else (tuple(skip) if skip else NOISE_ROW_TYPES)
        run = run_merge(table, members, apply=apply, only=str(inp.get("only") or "").strip(),
                        row_channels=row_channels, deadline=deadline, skip_row_types=skip,
                        sync_emails=str(inp.get("sync_emails") or "").strip().lower() in ("yes", "true", "1", "y", "on"))
        counts = run["counts"]
        result.update({"people": run["people"], "people_finished": run["finished"],
                       "people_remaining": len(run["remaining"]),
                       "rows_merged": counts["merge"], "rows_copied": counts["copy"], "rows_moved": counts["move"],
                       "rows_marked": counts["mark"], "rows_manual": counts["manual"],
                       "emails_created": run["emails"]["create"], "emails_updated": run["emails"]["update"],
                       "emails_unchanged": run["emails"]["unchanged"], "emails_missing": run["emails"]["missing"],
                       "emails_left": run["emails"]["left"],
                       "skipped": ["{}: {}".format(t, r) for r, t in run["skipped"]],
                       "report": "\n".join(run["lines"]),
                       "finished": not run["remaining"] and not run["failures"] and not run["emails"]["left"]})
        result["notes"] += run["notes"]
        if run["undo"]:
            result["undo_json"] = json.dumps(run["undo"], ensure_ascii=False, separators=(",", ":"))
        if run["failures"]:
            result["ok"], result["error"] = False, " | ".join(run["failures"])
        result["summary"] = summarize(dict(run, notes=result["notes"]), apply)
    except MergeError as error:
        result["ok"], result["error"] = False, str(error)
    except Exception as error:                                      # noqa: BLE001 - the recipe gets an answer
        result["ok"], result["error"] = False, "{}: {}".format(type(error).__name__, str(error)[:300])
    return finish(result, started)


def finish(result, started):
    result["seconds"] = int(time.time() - started)
    if result["error"] and not result["summary"]:
        result["summary"] = "FAILED: " + result["error"]
    return result
