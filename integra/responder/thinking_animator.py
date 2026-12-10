"""
thinking_animator.py -- the whole Python step of the recipe "Integra thinking animator".

Rotates the emoji on Integra's waiting line while Coursera's genie works. It runs beside the answer, never in its way:
the responder posts the answer as a new message and deletes the waiting line, the next update here then fails and
this stops. It also stops by itself after MAX_SECONDS (Workato cuts a Python step at 90).

Inputs: slack_bot_token, channel, ts (the waiting line), thinking_rotate (on, the default, or off).
The frames and the text must match THINKING_FRAMES / rotating_line in responder.py (test_responder checks).
"""
import json
import time
import urllib.request

FRAMES = (":coursera-party:", ":turn-think:", ":fidget-think:")
EVERY = 5
MAX_SECONDS = 80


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
    shown = 0
    if str(input.get("thinking_rotate") or "").strip().lower() != "off" and token and channel and ts:
        stop_at = time.time() + MAX_SECONDS
        while time.time() + EVERY < stop_at:
            time.sleep(EVERY)
            if not update(token, channel, ts, "Thinking… {}".format(FRAMES[(shown + 1) % len(FRAMES)])):
                break                       # the line is gone: the answer is there
            shown += 1
    return {"frames_shown": shown}
