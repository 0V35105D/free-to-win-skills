#!/usr/bin/env python3
"""Tests for the game-genres skill: 69 genre sheets + 1 variant, the index, the sources and scripts/find.py.

`audit()` holds the content rules. The planted-defect tests copy the skill to a temp dir, break one thing and
expect exactly the one matching problem, so a rule that stops firing is noticed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL = REPO_ROOT / "packs" / "godot-core" / "skills" / "game-genres"
VARIANT = "tactical-rpg-free-move"
SHEETS = 69

FAMILIES = [
    "Platforming and traversal", "Shooters", "Melee, stealth and dread", "Role-playing and runs", "Strategy and tactics",
    "Cards and boards", "Building and management", "Survival, gathering and cozy life", "Puzzles and words",
    "Story and investigation", "Vehicles, sport, rhythm and arcade", "Shared play and making things",
]
FIELDS = ["Family", "Matches", "Camera"]
HEADINGS = ["Defaults", "Feel", "Feel variants", "Pitch choices", "Later systems", "In a mashup"]
RULE = re.compile(r"\*\*[a-z0-9]+(?:-[a-z0-9]+)*\*\*: \S.* Why: \S.* Break it when: \S.*\.(?: \[s\d\d\](?:, \[s\d\d\])*)?")
UPSTREAM = {  # words that only make sense inside the project the sheets were adapted from
    phrase: re.compile(phrase, re.I)
    for phrase in ("grow it", "one-shot", "chipset", "not tested yet", "change it after play", "add it as a feature",
                   "our research", r"\braw(?: \(OCR\))?:", "the card says", r"\.claude/")
}
SLASH_COMMAND = re.compile(r"(?<![\w/.}>-])/[a-z]+(?:-[a-z]+)+\b")
LONG_QUOTE = re.compile(r"[\"“](?:[^\s\"”]+\s+){4,}[^\s\"”]+[\"”]")


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def section(text: str, heading: str) -> str:
    found = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return found.group(1) if found else ""


def bullets(body: str) -> list[str]:
    """Top-level list items, each on one line."""
    return [flat(item) for item in re.split(r"^- ", body, flags=re.M)[1:]]


def audit(skill: Path) -> list[str]:
    refs = skill / "references"
    problems: list[str] = []
    paths = sorted((refs / "genres").glob("*.md"))
    if len(paths) != SHEETS:
        problems.append(f"count: {len(paths)} sheets, expected {SHEETS}")
    index = (refs / "INDEX.md").read_text(encoding="utf-8")
    home = {}  # slug -> the family section of the index that lists it
    for family in re.findall(r"^## (.+)$", index, re.M):
        for slug in re.findall(r"^\| \[([a-z0-9-]+)\]\((?:genres/)?\1\.md\)", section(index, family), re.M):
            if slug in home:
                problems.append(f"index: {slug} is listed twice")
            home[slug] = family
    listed = [f for f in re.findall(r"^## (.+)$", index, re.M) if f in home.values()]
    if listed != FAMILIES:
        problems.append(f"index: families are {listed}")

    variant = refs / f"{VARIANT}.md"
    paths.append(variant)
    slugs = {p.stem for p in paths if p.is_file()}
    problems += [f"index: {s} has no sheet" for s in sorted(home.keys() - slugs)]
    problems += [f"index: {s} is not listed" for s in sorted(slugs - home.keys())]

    for path in paths:
        slug, text = path.stem, path.read_text(encoding="utf-8")
        if not text.startswith(f"# Genre: {slug}\n\n> "):
            problems.append(f"{slug}: title or one-line summary")
        head = text.split("\n## ")[0]
        fields = {name: value for name, value in re.findall(r"^- \*\*([^*]+):\*\* (\S.*)$", head, re.M)}
        problems += [f"{slug}: no {name} field" for name in FIELDS if name not in fields]
        if slug in home and "Family" in fields and fields["Family"] != home[slug]:
            problems.append(f"{slug}: family {fields['Family']} but the index says {home[slug]}")
        wanted = [h for h in HEADINGS if path != variant or h in ("Defaults", "Feel")]
        have = re.findall(r"^## (.+)$", text, re.M)
        problems += [f"{slug}: {have.count(h)} times ## {h}" for h in wanted if have.count(h) != 1]
        problems += [f"{slug}: ## {h} is empty" for h in wanted if h in have and not section(text, h).strip()]
        ids = []
        for name in ("Defaults", "Feel"):
            rules = bullets(section(text, name))
            if name in have and not rules:
                problems.append(f"{slug}: no rule under {name}")
            for rule in rules:
                ids.append(rule.split("**")[1] if rule.startswith("**") else rule[:30])
                if not RULE.fullmatch(rule):
                    problems.append(f"{slug}: rule {ids[-1]} lacks its id, Why: or Break it when:")
        problems += [f"{slug}: rule {i} twice" for i in sorted({i for i in ids if ids.count(i) > 1})]

    sources = (refs / "sources.md").read_text(encoding="utf-8")
    keys = re.findall(r"^\| `\[(s\d\d)\]` \|", sources, re.M)
    used: set[str] = set()
    for path in sorted(skill.rglob("*.md")):
        text = flat(path.read_text(encoding="utf-8"))
        name = path.stem
        if path.name == "sources.md":
            for line in sources.splitlines():
                if line.startswith("| `[") and not re.fullmatch(r"\| `\[s\d\d\]` \| [\w ,&-]+ \| <https?://\S+>(?: <https?://\S+>)* \|", line):
                    problems.append(f"sources: more than a link in {line[:12]}")
        else:
            if path.name != "INDEX.md":
                used |= set(re.findall(r"\[(s\d\d)\]", text))
            problems += [f"{name}: long quote {q[:40]}" for q in LONG_QUOTE.findall(re.sub(r"^--- .*? --- |`[^`]*`", "", text))]
            problems += [f"{name}: command {c}" for c in SLASH_COMMAND.findall(re.sub(r"\]\([^)]*\)|https?://\S+", "", text))]
        problems += [f"{name}: upstream wording {p}" for p, rx in UPSTREAM.items() if rx.search(text)]
    if len(keys) != len(set(keys)):
        problems.append("sources: a key is defined twice")
    problems += [f"sources: {k} is used but not defined" for k in sorted(used - set(keys))]
    problems += [f"sources: {k} is never used" for k in sorted(set(keys) - used)]
    return problems


def find(*args: str, skill: Path = SKILL) -> tuple[int, str]:
    proc = subprocess.run([sys.executable, "-B", str(skill / "scripts" / "find.py"), *args],
                          text=True, capture_output=True, timeout=30, check=False)
    return proc.returncode, proc.stdout


def top(query: str, skill: Path = SKILL) -> list[str]:
    return [s["slug"] for s in json.loads(find("--query", query, skill=skill)[1])["sheets"]]


# What a person would type, and the sheet that has to come first.
FIRST = {
    "party tactics battles without a grid": VARIANT,
    "grid tactics with a party that levels up": "tactical-rpg",
    "roguelike deckbuilder": "roguelike-deckbuilder",
    "solve a murder with clues": "detective",
    "side view, precise jumping, short levels": "platformer",
    "auto attack hordes and pick upgrades": "survivors-like",
    "grow crops through the seasons": "farming-life-sim",
    "belts and machines that automate production": "factory-automation",
    "hit notes on the beat": "rhythm",
    "chess with an AI opponent": "board-and-abstract",
    "launch objects and let physics solve it": "physics-puzzle",
    "hide from guards": "stealth",
    "race cars around a track": "racing",
    "place towers to stop waves": "tower-defense",
}


class TestGenreSheets(unittest.TestCase):
    def test_sheets_index_and_sources_are_complete_and_clean(self) -> None:
        self.assertEqual(audit(SKILL), [])

    def test_audit_catches_each_planted_defect(self) -> None:
        """One edit, exactly one problem, and the right one."""
        plants = [
            ("genres/detective.md", "Break it when: ", "Unless ", "detective: rule notebook lacks"),
            ("genres/detective.md", "Why: ", "Because ", "detective: rule notebook lacks"),
            (f"{VARIANT}.md", "Why: ", "Because ", f"{VARIANT}: rule path-budget lacks"),
            ("genres/detective.md", "## Pitch choices", "## Choices", "detective: 0 times ## Pitch choices"),
            ("genres/detective.md", "- **Matches:**", "- **Match:**", "detective: no Matches field"),
            ("genres/detective.md", "**Family:** Story and investigation", "**Family:** Shooters", "detective: family Shooters"),
            ("genres/detective.md", "**fill-the-blanks**", "**notebook**", "detective: rule notebook twice"),
            ("genres/detective.md", "keep many cases", "then say grow\n  it, keep many cases", "detective: upstream wording grow it"),
            ("genres/detective.md", "keep many cases", "run /new-case, keep many cases", "detective: command /new-case"),
            ("genres/detective.md", "keep many cases", "\"we wanted every clue to matter\", keep many cases", "detective: long quote"),
            ("genres/detective.md", "keep many cases", "[s99] keep many cases", "sources: s99 is used but not defined"),
            ("INDEX.md", "| [detective](genres/detective.md) |", "| detective |", "index: detective is not listed"),
            ("sources.md", "| `[s01]` | interview |", "| `[s01]` | interview: \"we did it\" |", "sources: more than a link"),
        ]
        for name, old, new, expected in plants:
            with self.subTest(expected), tempfile.TemporaryDirectory() as tmp:
                skill = Path(tmp) / "game-genres"
                shutil.copytree(SKILL, skill)
                path = skill / "references" / name
                text = path.read_text(encoding="utf-8")
                self.assertIn(old, text)
                path.write_text(text.replace(old, new, 1), encoding="utf-8")
                problems = audit(skill)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(problems[0].startswith(expected), problems)

    def test_audit_catches_missing_and_unlisted_sheets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill = Path(tmp) / "game-genres"
            shutil.copytree(SKILL, skill)
            genres = skill / "references" / "genres"
            (genres / "detective.md").rename(genres / "sleuth.md")
            problems = audit(skill)
            self.assertIn("index: detective has no sheet", problems)
            self.assertIn("index: sleuth is not listed", problems)


class TestFind(unittest.TestCase):
    def test_expected_sheet_comes_first(self) -> None:
        for query, slug in FIRST.items():
            with self.subTest(query):
                self.assertEqual(top(query)[:1], [slug])

    def test_every_sheet_is_found_by_its_own_name(self) -> None:
        for path in sorted((SKILL / "references" / "genres").glob("*.md")):
            with self.subTest(path.stem):
                self.assertEqual(top(path.stem.replace("-", " "))[:1], [path.stem])

    def test_result_shape(self) -> None:
        code, out = find("--query", "side view, precise jumping, short levels")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertTrue(1 <= len(data["sheets"]) <= 3)
        scores = [s["score"] for s in data["sheets"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for sheet in data["sheets"]:
            self.assertTrue((SKILL / sheet["path"]).is_file(), sheet["path"])
            self.assertTrue(sheet["matched"])
        table = section((SKILL / "references" / "mashups.md").read_text(encoding="utf-8"), "Who leads which system")
        rows = [r for r in table.splitlines() if r.startswith("| ") and not r.startswith("| System")]
        self.assertEqual(len(data["system_leaders"]), len(rows))
        self.assertIn("Input and camera", data["system_leaders"])

    def test_same_answer_every_time_and_three_at_most(self) -> None:
        broad = "shoot fight build explore race puzzle story cards monsters"
        self.assertEqual(len({find("--query", broad)[1] for _ in range(3)}), 1)
        self.assertLessEqual(len(top(broad)), 3)

    def test_no_match_and_bad_usage(self) -> None:
        code, out = find("--query", "xyzzy")
        self.assertEqual((code, json.loads(out)["sheets"]), (1, []))
        self.assertIn("hint", json.loads(out))
        self.assertEqual(find("--query", "the game")[0], 1)
        self.assertEqual(find()[0], 2)
        self.assertEqual(find("--nonsense")[0], 2)

    def test_list_has_all_families_and_sheets(self) -> None:
        code, out = find("--list")
        families = json.loads(out)["families"]
        self.assertEqual(code, 0)
        self.assertEqual(set(families), set(FAMILIES))
        slugs = [s for group in families.values() for s in group]
        self.assertEqual(len(slugs), SHEETS + 1)
        self.assertEqual(len(set(slugs)), SHEETS + 1)

    def test_ranking_cases_catch_a_reversed_sort(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill = Path(tmp) / "game-genres"
            shutil.copytree(SKILL, skill)
            script = skill / "scripts" / "find.py"
            text = script.read_text(encoding="utf-8")
            self.assertEqual(text.count("key=lambda r: (-r[0],"), 1)
            script.write_text(text.replace("key=lambda r: (-r[0],", "key=lambda r: (r[0],"), encoding="utf-8")
            wrong = [q for q, slug in FIRST.items() if top(q, skill)[:1] != [slug]]
            self.assertIn("race cars around a track", wrong)


if __name__ == "__main__":
    unittest.main()
