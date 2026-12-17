"""
render_preview.py -- see the profile pages without Slack.

    cd iprofile/preview && python3 render_preview.py [<slack user id>]

Runs iprofile.py in dry-run on the real table (read only; needs WORKATO_API_TOKEN in the environment or in
~/.zshrc), hides everybody else's name, and writes:

    profile_preview.html          the pages side by side, drawn like a Slack modal (an approximation: custom
                                  emoji show as small tags, fonts differ; the blocks are what Slack gets)
    view_home.json, view_badges.json, view_<activity>.json
                                  the exact view objects: paste one into https://app.slack.com/block-kit-builder
                                  (choose "Modal" first, then replace the JSON)

Nothing is sent anywhere.
"""

import html
import json
import os
import re
import sys
import types
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

try:
    import requests  # noqa: F401
except ImportError:                                       # a bare machine: stdlib stand-in, enough for the step
    shim = types.ModuleType("requests")

    class _Response(object):
        def __init__(self, status, text, headers):
            self.status_code, self.text, self.headers = status, text, headers

        def json(self):
            return json.loads(self.text)

    def _send(method, url, headers=None, json=None, params=None, timeout=30):      # noqa: A002
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        data = __import__("json").dumps(json).encode() if json is not None else None
        request = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return _Response(response.status, response.read().decode("utf-8"), dict(response.headers))
        except urllib.error.HTTPError as error:
            return _Response(error.code, error.read().decode("utf-8", "replace"), dict(error.headers))

    shim.post = lambda url, **kw: _send("POST", url, **kw)
    shim.get = lambda url, **kw: _send("GET", url, **kw)
    sys.modules["requests"] = shim

import iprofile as ip                                     # noqa: E402

EMOJI = {
    "sports_medal": "\U0001F3C5", "fire": "\U0001F525", "trophy": "\U0001F3C6", "calendar": "\U0001F4C6",
    "medal": "\U0001F396", "star2": "\U0001F31F", "snowflake": "❄️", "crossed_swords": "⚔️",
    "dart": "\U0001F3AF", "checkered_flag": "\U0001F3C1", "crown": "\U0001F451", "seedling": "\U0001F331",
    "hourglass_flowing_sand": "⏳", "large_green_square": "\U0001F7E9", "white_large_square": "⬜",
    "white_check_mark": "✅", "arrow_left": "⬅️", "arrows_counterclockwise": "\U0001F504",
    "first_place_medal": "\U0001F947", "second_place_medal": "\U0001F948", "third_place_medal": "\U0001F949",
    "athletic_shoe": "\U0001F45F", "brain": "\U0001F9E0", "books": "\U0001F4DA", "weight_lifter": "\U0001F3CB️",
    "person_in_lotus_position": "\U0001F9D8", "wind_blowing_face": "\U0001F32C️", "crescent_moon": "\U0001F319",
    "heartpulse": "\U0001F497", "pray": "\U0001F64F", "leg": "\U0001F9B5", "runner": "\U0001F3C3",
    "swimmer": "\U0001F3CA", "wave": "\U0001F44B", "sleeping": "\U0001F634", "repeat": "\U0001F501",
    "compass": "\U0001F9ED", "jigsaw": "\U0001F9E9", "trident": "\U0001F531", "sunny": "☀️",
    "star": "⭐", "house": "\U0001F3E0", "warning": "⚠️", "droplet": "\U0001F4A7",
    "bicyclist": "\U0001F6B4", "stairs": "\U0001FA9C", "dancer": "\U0001F483", "writing_hand": "✍️",
    "bulb": "\U0001F4A1",
}


def inline(text):
    """Slack mrkdwn -> HTML for the few things the profile uses."""
    text = html.escape(text)
    pills = []

    def emoji(match):
        name = match.group(1)
        pills.append(EMOJI.get(name) or '<span class="custom">:{}:</span>'.format(name))
        return "\x00{}\x00".format(len(pills) - 1)

    text = re.sub(r":([a-z0-9_+\-]+):", emoji, text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*([^*\n]+)\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w])_([^_\n]+)_(?![\w])", r"<i>\1</i>", text)
    text = text.replace("\n", "<br>")
    return re.sub("\x00(\\d+)\x00", lambda m: pills[int(m.group(1))], text)


def button(element, small=False):
    cls = "btn" + (" primary" if element.get("style") == "primary" else "")
    return '<span class="{}">{}</span>'.format(cls, inline(element["text"]["text"]))


def select(element):
    chosen = (element.get("initial_option") or {}).get("text", {}).get("text") or element["placeholder"]["text"]
    return '<span class="select">{} <span class="caret">▾</span></span>'.format(inline(chosen))


def accessory(item):
    if item["type"] == "image":
        return '<img class="avatar" src="{}" alt="">'.format(html.escape(item["image_url"])) \
            if item["image_url"].startswith("data:") else '<span class="avatar">\U0001F642</span>'
    if item["type"] == "button":
        return button(item)
    if item["type"] == "static_select":
        return select(item)
    return ""


def render_block(block):
    kind = block["type"]
    if kind == "divider":
        return "<hr>"
    if kind == "section":
        body = ""
        if block.get("text"):
            body += '<div class="text">{}</div>'.format(inline(block["text"]["text"]))
        if block.get("fields"):
            body += '<div class="fields">{}</div>'.format(
                "".join('<div class="field">{}</div>'.format(inline(f["text"])) for f in block["fields"]))
        side = '<div class="side">{}</div>'.format(accessory(block["accessory"])) if block.get("accessory") else ""
        return '<div class="section"><div class="main">{}</div>{}</div>'.format(body, side)
    if kind == "context":
        return '<div class="context">{}</div>'.format(
            " ".join(inline(e["text"]) for e in block["elements"] if "text" in e))
    if kind == "actions":
        parts = [button(e) if e["type"] == "button" else select(e) for e in block["elements"]]
        return '<div class="actions">{}</div>'.format("".join(parts))
    if kind == "image":
        return '<div class="banner">banner image · {}</div>'.format(html.escape(block.get("alt_text", "")))
    if kind == "data_visualization":
        return '<div class="banner">chart · {}</div>'.format(html.escape(block.get("title", "")))
    if kind == "header":
        return '<h3>{}</h3>'.format(inline(block["text"]["text"]))
    return '<div class="context">[{}]</div>'.format(kind)


def render_modal(view, caption):
    return ('<div class="col"><div class="caption">{}</div><div class="modal"><div class="bar"><span class="title">{}'
            '</span><span class="x">✕</span></div><div class="body">{}</div><div class="foot">'
            '<span class="btn">{}</span></div></div></div>').format(
        html.escape(caption), html.escape(view["title"]["text"]), "".join(render_block(b) for b in view["blocks"]),
        html.escape(view["close"]["text"]))


CSS = """
body{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;background:#e8e8e8;margin:0;padding:24px;color:#1d1c1d}
h1{font-size:18px;margin:0 0 4px}.note{font-size:13px;color:#555;margin:0 0 18px;max-width:1100px}
.row{display:flex;gap:22px;align-items:flex-start;flex-wrap:wrap}.col{width:520px}
.caption{font-size:12px;font-weight:700;color:#555;margin:0 0 6px;text-transform:uppercase;letter-spacing:.04em}
.modal{background:#fff;border-radius:12px;box-shadow:0 8px 30px rgba(0,0,0,.25);overflow:hidden}
.bar{display:flex;justify-content:space-between;padding:16px 20px;border-bottom:1px solid #ddd}
.title{font-size:18px;font-weight:900}.x{color:#666}.body{padding:14px 20px;font-size:15px;line-height:1.4667}
.foot{border-top:1px solid #ddd;padding:12px 20px;text-align:right}
.section{display:flex;justify-content:space-between;gap:12px;margin:6px 0}.main{flex:1;min-width:0}
.side{flex:none}.avatar{width:72px;height:72px;border-radius:6px;background:#dde;display:flex;align-items:center;
justify-content:center;font-size:34px}
.fields{display:grid;grid-template-columns:1fr 1fr;gap:10px 16px;margin-top:4px}
.context{font-size:12.5px;color:#616061;margin:2px 0 8px}hr{border:0;border-top:1px solid #ddd;margin:10px 0}
.actions{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}
.btn{display:inline-block;border:1px solid #bbb;border-radius:6px;padding:5px 12px;font-size:14px;font-weight:700;background:#fff}
.btn.primary{background:#007a5a;color:#fff;border-color:#007a5a}
.select{display:inline-block;border:1px solid #bbb;border-radius:6px;padding:5px 12px;font-size:14px;background:#fff}
code{background:#f8f8f8;border:1px solid #e8e8e8;border-radius:3px;padding:0 3px;color:#c01343;font-size:90%}
.custom{background:#eef;border-radius:8px;padding:0 5px;font-size:11px;color:#446}
.banner{margin:6px 0;background:#eef2f7;border:1px dashed #9ab;border-radius:6px;padding:14px;text-align:center;color:#567;font-size:13px}
"""


def anonymise(text, rows, me):
    """Everybody else's name becomes 'Teammate A', 'Teammate B', ... in the saved files."""
    names = sorted({r.get("name") for r in rows if r.get("id") != me and r.get("name")}, key=len, reverse=True)
    for i, name in enumerate(names):
        text = text.replace(name, "Teammate {}".format(chr(65 + i % 26) + (str(i // 26) if i >= 26 else "")))
    return text


def main():
    token = os.environ.get("WORKATO_API_TOKEN")
    if not token:
        for line in open(os.path.expanduser("~/.zshrc")):
            m = re.match(r'^\s*[Ee]xport\s+WORKATO_API_TOKEN=["\']?([^"\'\s]+)', line)
            if m:
                token = m.group(1)
    if not token:
        sys.exit("Set WORKATO_API_TOKEN first.")
    me = sys.argv[1] if len(sys.argv) > 1 else "U038ZCDAY6P"
    everyone = ip.fetch_rows(token, {"row_type": {"$in": [n + "_users" for n in sorted(set(ip.ACTIVITIES) | set(ip.SPOT))]}},
                             select=["id", "name"])
    pages = [("home", "Overview - what opens first"), ("pushup", "Details - one activity"),
             ("leaders:pushup", "Leaders button (photos show in Slack)"), ("badges", "Badges page")]
    own = [r for r in ip.fetch_rows(token, {"id": {"$eq": me}}) if str(r.get("row_type")).endswith("_users")]
    quiet = sorted(own, key=lambda r: str(r.get("updated_at")))[:1]
    if quiet:
        pages.append((ip.activity_name(quiet[0]["row_type"]), "Details - a quiet activity"))
    cols = []
    for target, caption in pages:
        out = ip.main({"workato_dev_api": token, "user_id": me, "activity": target, "dry_run": "on",
                       "picker": "on" if target == "pushup" else ""})
        text = anonymise(out["view_json"], everyone, me)
        view = json.loads(text)
        with open(os.path.join(HERE, "view_{}.json".format(target.replace(":", "_"))), "w") as handle:
            json.dump(view, handle, indent=2)
        cols.append(render_modal(view, caption))
        print("{:10s} {:3d} blocks, {} ms".format(target, out["blocks"], out["ms_total"]))
    page = ("<!doctype html><meta charset='utf-8'><title>iProfile preview</title><style>{}</style>"
            "<h1>iProfile 2.0 - preview</h1><p class='note'>Real numbers, other people's names hidden. Drawn like a "
            "Slack modal but not by Slack: custom emoji show as small tags, banners as dashed boxes, the photo as a "
            "face. The dropdown on the second page is the optional picker (picker=on).</p>"
            "<div class='row'>{}</div>").format(CSS, "".join(cols))
    with open(os.path.join(HERE, "profile_preview.html"), "w") as handle:
        handle.write(page)
    print("wrote profile_preview.html")


if __name__ == "__main__":
    main()
