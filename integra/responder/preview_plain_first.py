"""Shows what Integra tells its genie for one question, for each kind of asker (technical, business, leader), and with
plain_first on and off. Nothing is sent anywhere.
    python3 preview_plain_first.py "why did the quote not sync to netsuite?"
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import responder as r                                          # noqa: E402

question = " ".join(sys.argv[1:]) or "why did the quote not sync from salesforce to netsuite?"
print("Question:", question)
print("Counts as a problem question (ERROR_ASK):", bool(r.ERROR_ASK.search(question)))
for title in ("Senior Integrations Engineer", "Account Executive", "VP of Finance"):
    audience = r.audience_of(title)
    for plain in (True, False):
        task = r.task_instructions({}, question, direct={"asked_in": "direct message", "search": {},
                                                         "role": {"audience": audience}}, plain_first=plain)
        notes = [line for line in task.split("\n") if line.startswith(("audience_note:", "plain_first_note:"))]
        print("\n=== job title {!r} -> {} · plain_first {}".format(title, audience, "on" if plain else "off"))
        for line in notes:
            print("  " + line[:220] + ("..." if len(line) > 220 else ""))
