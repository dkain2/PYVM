"""
Copies what info.py shares with spotter/spotter.py and leaderboard/leaderboard.py into info.py, between its two SYNCED markers.

A Workato step is one file, so the badge engine, the activity facts, the board ranking and the weekly top three are COPIED, not
imported. This script makes the copy (so it is verbatim) and test_info.py fails if the copy ever differs from its source.

    python3 sync_from_spotter.py            # show whether info.py is in step
    python3 sync_from_spotter.py --write    # rewrite the block in info.py from the two sources

Copied word for word, each in its own file's order (a later name may use an earlier one when info.py loads):
    spotter.py       SPOTTER_CONSTANTS / SPOTTER_FUNCTIONS below: the badge families, streak milestones, golden odds, record and
                     milestone ladders, the Great Walk route, the date helpers, the badge engine
    leaderboard.py   BOARD_CONSTANTS / BOARD_FUNCTIONS: who qualifies, ranks and ties, the sealed board snapshot and its
                     reader, and the weekly top three (compute_weekly)
Generated from spotter.py's ACTIVITIES and ICONS: ACTIVITY_FACTS (name, unit, family, icon, tier ladder of each keyword).
"""

import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPOTTER = os.path.join(HERE, "..", "spotter", "spotter.py")
BOARD = os.path.join(HERE, "..", "leaderboard", "leaderboard.py")
INFO = os.path.join(HERE, "info.py")
BEGIN = "# >>> SYNCED FROM spotter/spotter.py AND leaderboard/leaderboard.py -- do not edit by hand: python3 sync_from_spotter.py --write >>>"
END = "# <<< SYNCED FROM spotter/spotter.py AND leaderboard/leaderboard.py <<<"

SPOTTER_CONSTANTS = ("DEFAULT_TZ_OFFSET", "STREAK_MILESTONES", "TRIGGER_ALIASES", "BADGE_FAMILIES", "FOUNDING_DAYS", "TRIPLE",
                     "BADGE_CHASE",
                     # what the guide says about the game: its numbers are Spotter's, never typed in twice
                     "GOLDEN_TS_CUTOFF", "GOLDEN_COOLDOWN_DAYS", "SET_BASED", "FIXED_COUNT", "MAX_LOG_CHARS", "NIGHT_HOURS",
                     "EARLY_HOURS", "AMOUNT_REACTIONS", "QUIET_VERB", "CHANNEL_LADDERS", "CHANNEL_MILESTONE_MIN_PEOPLE",
                     "NO_MILESTONE", "PERSONAL_MARKS", "JOURNEY_NAME", "JOURNEY_STRIDE_M", "ROUTE", "LEG_KM", "STOP_KM", "LAP_KM")
SPOTTER_FUNCTIONS = ("as_date", "split_dates", "_monday", "badge_dates", "badge_counts", "top_badges", "badge_progress",
                     "next_badges", "badge_person", "local_now", "local_today", "_hours", "_great_circle_km", "steps_to_km",
                     "km_to_steps")
BOARD_CONSTANTS = ("MIN_DAYS", "SNAPSHOT_SUFFIX", "STORE_COLUMNS", "RANK, TOTAL, BEST, BEST_SET, DAYS", "SERIES", "WEEK_DAYS",
                   "WEEK_TOLERANCE_DAYS", "WEEKLY_TOP", "TOTAL_COLUMNS", "SEAL", "MEDALS")
BOARD_FUNCTIONS = ("session_list", "_numbers", "_dates", "humanize", "assign_ranks", "rank_text", "person_key", "qualify",
                   "getting_started", "parse_snapshot", "unseal", "read_snapshot", "_run_time_of", "weekly_applies",
                   "weekly_baseline", "_saved", "run_gains", "boards_in_a_row", "compute_weekly")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def target_name(node):
    """'X' for X = ..., 'A, B' for A, B = ...; None for anything else."""
    if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
        return None
    target = node.targets[0]
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Tuple) and all(isinstance(e, ast.Name) for e in target.elts):
        return ", ".join(e.id for e in target.elts)
    return None


def segments(source, constants, functions, with_badges=False):
    """[(line, name, source text)] of the wanted top-level constants and functions, in the file's own order. with_badges also takes
    Spotter's BADGES dict and the loop that fills it."""
    tree = ast.parse(source)
    found = []
    for node in tree.body:
        text = ast.get_source_segment(source, node)
        name = target_name(node)
        if name is not None and (name in constants or (with_badges and name == "BADGES")):
            found.append((node.lineno, name, text))
        elif isinstance(node, ast.FunctionDef) and node.name in functions:
            found.append((node.lineno, node.name, text))
        elif with_badges and isinstance(node, ast.For) and "BADGE_FAMILIES" in ast.dump(node.iter):
            found.append((node.lineno, "BADGES_LOOP", text))
    return sorted(found)


def facts():
    """ACTIVITY_FACTS text, generated from the live ACTIVITIES and ICONS of spotter.py."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("spotter_for_sync", SPOTTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    lines = ["# One entry per trigger word, from ACTIVITIES and ICONS: name, unit (plural, singular), family, emoji, tier",
             "# ladder (threshold, name; lowest rung first). Generated: do not edit.",
             "ACTIVITY_FACTS = {"]
    for key, spec_ in module.ACTIVITIES.items():
        ladder = sorted((int(t), str(n)) for t, n in (spec_.get("tiers") or []))
        lines.append("    {!r}: {{".format(key))
        lines.append("        \"name\": {!r}, \"unit\": {!r}, \"unit1\": {!r}, \"family\": {!r}, \"icon\": {!r},".format(
            spec_["name"], spec_["unit_plural"], spec_["unit_singular"], spec_["family"], module.ICONS.get(key, "")))
        lines.append("        \"row_type\": {!r},".format(spec_["row_type"]))
        lines.append("        \"tiers\": {!r}}},".format(ladder))
    lines.append("}")
    return "\n".join(lines)


def emit(parts, source, constants, functions, badges):
    found = segments(source, constants, functions, badges)
    names = {name for _line, name, _text in found}
    missing = [n for n in constants + functions if n not in names]
    if missing:
        raise SystemExit("the source no longer has: " + ", ".join(missing))
    for _line, _name, text in found:
        parts.append(text)
        parts.append("")
        if text.startswith("def "):
            parts.append("")


def block():
    parts = [BEGIN, "", "# ---- from spotter/spotter.py", ""]
    emit(parts, read(SPOTTER), SPOTTER_CONSTANTS, SPOTTER_FUNCTIONS, True)
    parts += [facts(), "", "", "# ---- from leaderboard/leaderboard.py", ""]
    emit(parts, read(BOARD), BOARD_CONSTANTS, BOARD_FUNCTIONS, False)
    parts.append(END)
    return "\n".join(parts) + "\n"


def current(info_text):
    start, stop = info_text.index(BEGIN), info_text.index(END) + len(END)
    return info_text[start:stop] + "\n", start, stop


def main():
    wanted = block()
    info_text = read(INFO)
    if BEGIN not in info_text or END not in info_text:
        print("info.py has no SYNCED markers yet")
        return 1
    have, start, stop = current(info_text)
    if have == wanted:
        print("info.py is in step with spotter.py and leaderboard.py")
        return 0
    if "--write" not in sys.argv:
        print("info.py is OUT OF STEP with its sources: run with --write")
        return 1
    new = info_text[:start] + wanted.rstrip("\n") + info_text[stop:]
    with open(INFO, "w", encoding="utf-8") as handle:
        handle.write(new)
    print("info.py rewritten from spotter.py and leaderboard.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
