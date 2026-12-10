"""Builds merge_users_step.py, the one self-contained file to paste into a Workato Python step.

    python3 build_merge_step.py            # writes merge_users_step.py next to this file
    python3 build_merge_step.py --check    # exits 1 if the file on disk is not what a build would write

A Workato step cannot import another file, and the merge uses Spotter's own streak, tier and table
code. So this takes exactly the top-level pieces of ../spotter/spotter.py that merge_users.py names
(spotter.X), plus everything those pieces use in turn, and puts them in front of merge_users.py
(without its command line). Nothing is copied by hand: change Spotter, run this again.
"""

import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPOTTER = os.path.join(HERE, "..", "spotter", "spotter.py")
CORE = os.path.join(HERE, "merge_users.py")
OUT = os.path.join(HERE, "merge_users_step.py")
COMMAND_LINE = "# ==== COMMAND LINE"

HEADER = '''"""Merge old Slack ids into new ones -- a Workato Python step.   GENERATED: do not edit.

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
'''


def top_level(tree):
    """{name: node} for every top-level function, class or assignment in a module."""
    found = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            found[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        found[name.id] = node
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found[node.target.id] = node
    return found


def used_names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def core_text():
    text = open(CORE, encoding="utf-8").read()
    text = text.split(COMMAND_LINE)[0]
    docstring = ast.parse(text).body[0]
    if isinstance(docstring, ast.Expr) and isinstance(getattr(docstring, "value", None), ast.Constant):
        lines = text.split("\n")
        text = "\n".join(lines[:docstring.lineno - 1] + lines[docstring.end_lineno:])   # the command-line help
    text = "\n".join(line for line in text.split("\n") if "# BUILD: removed" not in line)
    text = text.replace("SPOTTER_NS = vars(spotter)                                    # BUILD: SPOTTER_NS = globals()",
                        "SPOTTER_NS = globals()")
    return text


def build():
    spotter_source = open(SPOTTER, encoding="utf-8").read()
    tree = ast.parse(spotter_source)
    defs = top_level(tree)
    core = core_text()
    own = top_level(ast.parse(core))

    wanted = set(re.findall(r"\bspotter\.(?!py\b)([A-Za-z_][A-Za-z0-9_]*)", core))
    chosen, queue = set(), sorted(wanted)
    while queue:
        name = queue.pop()
        if name in chosen:
            continue
        if name not in defs:
            raise SystemExit("spotter.py has no top-level {!r}".format(name))
        chosen.add(name)
        queue += [n for n in used_names(defs[name]) if n in defs and n not in chosen]

    nodes = sorted({id(defs[n]): defs[n] for n in chosen}.values(), key=lambda n: n.lineno)
    clash = sorted({n for node in nodes for n in top_level(ast.Module(body=[node], type_ignores=[]))} & set(own))
    if clash:
        raise SystemExit("names defined by both spotter.py and merge_users.py: " + ", ".join(clash))

    imports = "\n".join(spotter_source.split("\n")[:80])
    imports = "\n".join(line for line in imports.split("\n") if re.match(r"^(import|from) ", line))
    pieces = [ast.get_source_segment(spotter_source, node) for node in nodes]
    body = core.replace("\n", "\n")
    body = re.sub(r"\bspotter\.(?!py\b)(?=[A-Za-z_])", "", body)
    banner = "\n\n# " + "=" * 74 + "\n# {}\n# " + "=" * 74 + "\n\n"
    return (HEADER + imports + banner.format("From spotter/spotter.py ({} pieces)".format(len(pieces)))
            + "\n\n\n".join(pieces) + banner.format("From merge_users/merge_users.py") + body.rstrip() + "\n")


def main(argv):
    text = build()
    compile(text, "merge_users_step.py", "exec")
    if "--check" in argv:
        same = os.path.exists(OUT) and open(OUT, encoding="utf-8").read() == text
        print("merge_users_step.py is up to date" if same else "merge_users_step.py is OUT OF DATE: run build_merge_step.py")
        return 0 if same else 1
    with open(OUT, "w", encoding="utf-8") as handle:
        handle.write(text)
    print("wrote {} ({:,} lines, {:,} bytes)".format(OUT, text.count("\n"), len(text.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
