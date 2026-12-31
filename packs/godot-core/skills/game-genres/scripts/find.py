#!/usr/bin/env python3
"""Pick the genre sheets that fit an idea (stdlib only, no network, same answer every time).

Usage:
  python3 find.py --query "side view, precise jumping, short levels"
  python3 find.py --list
Query with verbs, camera and structure in plain words. Sheets carry no game titles, so say what a named
game does instead of its name.
Output: one JSON object. "sheets" holds 1 to 3 matches, best first, with the words that matched;
"system_leaders" says which parent leads which system when you join two of them (references/mashups.md).
Exit code 1 when nothing matches.
"""
import json
import math
import pathlib
import re
import sys

REFS = pathlib.Path(__file__).resolve().parent.parent / "references"
STOP = set("a an and are as at be but by do for from game games get has have i if in into is it its like make me my of on "
           "or our own player play playing so some something that the their them then there they this to up us want "
           "we where which who with you your".split())
# points for one query word found in: the slug, a phrase of the Matches line, the one-line summary, the rest
SLUG, MATCH, SUMMARY, BODY = 8, 5, 3, 1
PHRASE = 6  # extra, per word, when a whole slug or Matches phrase of two or more words is in the query


def words(text):
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP:
            continue
        for end, repl in (("ies", "y"), ("ing", ""), ("ers", ""), ("er", ""), ("s", "")):
            if w.endswith(end) and len(w) - len(end) >= 3:
                w = w[: -len(end)] + repl
                break
        if len(w) > 3 and w[-1] == w[-2]:  # running -> runn -> run
            w = w[:-1]
        out.append(w)
    return out


def load():
    sheets = []
    for path in [*sorted((REFS / "genres").glob("*.md")), REFS / "tactical-rpg-free-move.md"]:
        text = path.read_text(encoding="utf-8")
        field = lambda name: re.search(rf"^- \*\*{name}:\*\* (.*)$", text, re.M).group(1)  # noqa: E731
        sheets.append({
            "slug": path.stem, "path": path.relative_to(REFS.parent).as_posix(), "family": field("Family"),
            "is": re.search(r"^> (.*)$", text, re.M).group(1),
            "phrases": [path.stem.replace("-", " "), *(p.strip() for p in field("Matches").split(","))], "text": text})
    return sheets


def rank(sheets, query):
    q = list(dict.fromkeys(words(query)))
    line = " " + " ".join(words(query)) + " "
    body = [set(words(s["text"])) for s in sheets]
    rare = {w: math.log((1 + len(sheets)) / (1 + sum(w in b for b in body))) + 1 for w in q}
    out = []
    for s, everything in zip(sheets, body):
        slug, match, summary = set(words(s["slug"])), set(words(" ".join(s["phrases"][1:]))), set(words(s["is"]))
        score, hits = 0.0, []
        for w in q:
            points = SLUG if w in slug else MATCH if w in match else SUMMARY if w in summary else BODY if w in everything else 0
            score += points * rare[w]
            if points > BODY:
                hits.append(w)
        phrases = {" ".join(words(p)) for p in s["phrases"]}
        score += sum(PHRASE * (p.count(" ") + 1) for p in phrases if " " in p and f" {p} " in line)
        if hits:
            out.append((round(score, 1), s, hits))
    out.sort(key=lambda r: (-r[0], r[1]["slug"]))
    return [r for r in out if r[0] >= out[0][0] * 0.5][:3] if out else []


def leaders():
    table = (REFS / "mashups.md").read_text(encoding="utf-8").split("| System | Leader |")[1].split("\n\n")[0]
    return {a.strip(): b.strip() for a, b in re.findall(r"^\| ([^|]+) \| ([^|]+) \|$", table, re.M) if set(a) != {"-"}}


def main(argv):
    if argv == ["--list"]:
        families = {}
        for s in load():
            families.setdefault(s["family"], []).append(s["slug"])
        print(json.dumps({"ok": True, "families": families}, indent=1))
        return 0
    if len(argv) < 2 or argv[0] != "--query":
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    query = " ".join(argv[1:])
    found = rank(load(), query)
    if not found:
        print(json.dumps({"ok": False, "query": query, "sheets": [], "hint": "No match. Name the verb the player repeats, the "
                          "camera and the structure instead of a game title, or read references/INDEX.md."}, indent=1))
        return 1
    print(json.dumps({"ok": True, "query": query, "sheets": [
        {"slug": s["slug"], "path": s["path"], "is": s["is"], "score": score, "matched": hits} for score, s, hits in found],
        "system_leaders": leaders()}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
