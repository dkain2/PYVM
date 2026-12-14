"""
thinking_animator.py -- the whole Python step of the recipe "Integra thinking animator".

Keeps Integra's waiting line moving while Coursera's genie works. It runs beside the answer, never in its way: the
responder posts the answer as a new message and deletes the waiting line, the next update here then fails and this
stops. One step stops by itself after MAX_SECONDS (Workato cuts a Python step at 90), so the recipe runs this same code
in PARTS steps one after another (input `part` = 1, 2, 3): about four minutes in all. A part that finds the line gone
stops at its first update.

Inputs: channel, ts (the waiting line), thinking_rotate, part (1 when blank), slack_bot_token.
    thinking_rotate = on (the default): the words change every EVERY seconds and so does the icon (FRAMES);
                      still: the words change, the icon stays :loading-2:;  off: nothing is changed.
2026-12-11, the user's ask: "a first answer takes minutes: show something new every 5 seconds so nobody gets bored".
PHRASES: 45 short lines, none twice in one wait; then STILL_WORKING takes turns until the answer is there.
The frames and the text must match THINKING_FRAMES / rotating_line in responder.py (test_responder checks).
"""
import json
import time
import urllib.request

FRAMES = (":coursera-party:", ":turn-think:", ":fidget-think:")
STILL = ":loading-2:"
EVERY = 5
MAX_SECONDS = 80
PER_PART = MAX_SECONDS // EVERY - 1        # updates one part makes (each waits EVERY seconds first)
PARTS = 3
# 2026-12-11, the user: "too repetitive, add 20 more short ones, like dicing up, mixing, checking". One line per
# update, none twice in a wait of PARTS * PER_PART updates (45); after that STILL_WORKING takes turns.
PHRASES = ("Getting the project", "Scanning the recipes", "Pinpointing the recipe", "Opening the steps",
           "Dicing it up", "Checking the trigger", "Tracing the source", "Mixing it together", "Following the data",
           "Peeking at the target", "Sorting the fields", "Matching the mappings", "Stirring the pot",
           "Reading the lookups", "Checking the tables", "Digging deeper", "Sifting the details",
           "Looking at recent runs", "Untangling the flow", "Shaking it up", "Connecting the dots",
           "Joining the pieces", "Testing a hunch", "Cross-checking", "Lining things up", "Zooming in",
           "Filtering the noise", "Weighing the options", "Brewing the reply", "Squeezing out the answer",
           "Polishing the facts", "Checking again", "Writing it down", "Trimming it short", "Tidying up",
           "Double-checking", "Adding the links", "Final touches", "Almost there", "Wrapping it up",
           "Nearly done", "Last look", "Hang tight", "Just a moment", "Any second now")
STILL_WORKING = ("Still on it", "One more check", "Taking a closer look")


def line(shown, mode="on"):
    """The waiting line for update number `shown` (0 first) of the whole wait."""
    phrase = PHRASES[shown] if shown < len(PHRASES) else STILL_WORKING[(shown - len(PHRASES)) % len(STILL_WORKING)]
    return "{}… {}".format(phrase, STILL if mode == "still" else FRAMES[(shown + 1) % len(FRAMES)])


def update(token, channel, ts, text):
    body = {"channel": channel, "ts": ts, "text": "", "attachments": [],
            "blocks": [{"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}]}
    request = urllib.request.Request("https://slack.com/api/chat.update", data=json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": "Bearer " + token,
                                              "Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return bool(json.loads(response.read().decode("utf-8")).get("ok"))
    except Exception:                                             # noqa: BLE001 - an animation never fails a job
        return False


def main(input):
    token = str(input.get("slack_bot_token") or "").strip()
    channel, ts = str(input.get("channel") or "").strip(), str(input.get("ts") or "").strip()
    mode = str(input.get("thinking_rotate") or "").strip().lower() or "on"
    part = str(input.get("part") or "1").strip()
    part = int(part) if part.isdigit() and 1 <= int(part) <= PARTS else 1
    shown, start = 0, (part - 1) * PER_PART
    if mode != "off" and token and channel and ts:
        stop_at = time.time() + MAX_SECONDS
        while time.time() + EVERY < stop_at and shown < PER_PART:
            time.sleep(EVERY)
            if not update(token, channel, ts, line(start + shown, mode)):
                break                       # the line is gone: the answer is there
            shown += 1
    return {"frames_shown": shown}
