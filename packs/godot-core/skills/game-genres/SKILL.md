---
name: game-genres
description: "Genre sheets for a game idea or mashup: first-minute defaults, feel rules with why and when to break them, pitch choices, what to leave for later. 69 genres."
---

# Genre sheets

A sheet holds what players of a genre expect in the first minute, so the build starts from good defaults and the user's
own idea gets the attention. Sheets fill gaps. They never overrule what the user said.

## Find the sheet

```
python3 ${CLAUDE_SKILL_DIR}/scripts/find.py --query "side view, precise jumping, short levels"
```

- Query with the verb the player repeats, the camera and the structure. When the user names a game, translate it into
  those words first: the sheets carry no titles.
- It returns one to three sheets with the words that matched, and the table of who leads which system. Read those sheets,
  not the folder. `--list` shows all slugs by family; [references/INDEX.md](references/INDEX.md) is the same map with a
  line on each genre and the meaning of the camera words.
- No match, or a poor one: say so, take the nearest camera and structure, and mark the rest as guesses.

## Use it

1. **User first.** Write down what the user already decided. Drop every sheet rule that contradicts it.
2. **Take Defaults and Feel.** Each rule has a *Why* and a *Break it when*. If the condition is true for this game, break
   the rule and say so in one line.
3. **Fill the open pitch choices** with the `(default)` option and mark each one *(guessed)*, so the user can overturn it.
   Ask only about a choice that would change the first slice.
4. **Pick one feel variant,** or name the mix. Two variants at once is usually no variant.
5. **Leave Later systems out** of the first slice, even the cheap ones. When the user asked for one by name, it is in, and
   something else goes.
6. **Numbers are starting points.** An enemy variety floor or a duration is a hypothesis until someone plays it.

## Two or more genres

Read [references/mashups.md](references/mashups.md). Give every system one leading genre, take the other genre's rules for
everything it leads, and build the seam (the moment where one verb changes the other's system) before either half alone.

## Special cases

- **Tactics without tiles:** [references/tactical-rpg-free-move.md](references/tactical-rpg-free-move.md) replaces the grid
  rules: path-length budgets, sight from body edges, area shapes, threat rings, and an undo that restores navigation.
- **Online genres:** without a server the first slice uses one shared screen or bots, named as bots. It shows whether the
  idea is fun, not whether it holds up over a network.
- **Evidence: thin** in a sheet names what no source was found for. Keys such as `[s01]` resolve in
  [references/sources.md](references/sources.md); open the page before you repeat a claim from it.

## Hand over

List the sheets used, the rules you broke with the reason, every guessed choice, and what was left for later. The
`game-craft` skill turns that into a brief; `game-playtest` finds out whether the defaults were right.
