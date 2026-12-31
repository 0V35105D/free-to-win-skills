# Mutation bench

A check that has never failed proves nothing. Plant one fault, and watch it fail for the right reason.

## Steps

1. Copy the project to a new temporary folder, without `.godot/`. Never plant a fault in the working tree.
2. Run the check on the clean copy. It must pass.
3. Plant **one** fault, and confirm the game really behaves differently.
4. Delete old output, such as screenshots, `trace.jsonl` and packs, so an old file can't pass for a new one.
5. Run the check. It must fail **and name the fault**: the test, tick, field or file. Failing for another reason counts
   as not caught.
6. After any edit to a check, run every fault again, and the clean copy too.

```bash
bench=$(mktemp -d)
git archive HEAD | tar -x -C "$bench"
sed -i 's/hp -= damage/hp += damage/' "$bench/game/unit.gd"
"$bench/scripts/check.sh"   # must fail, naming the damage test
```

`git archive` copies the last commit, so commit or copy your changes first.

## Faults worth planting

| Area | Fault | Expected reason |
| --- | --- | --- |
| Rules | Flip a sign or a comparison | The test for that rule |
| Tests | Make a test return nothing | `returned <null>, not true` |
| Errors | Call a method on `null` in a helper | `engine error logged` |
| Scenes | Point a script path at a missing file | `load res://….tscn` |
| Nodes | Create a node and never free it | `leaked 1 orphan node(s)` |
| Startup | Call `quit(0)` from an autoload | No `N passed, 0 failed` line |
| Input | Disconnect a button's signal | `waitfor` reports `not met after N ticks` |
| Images | Hide the only visible node | `the frame is blank` |
| Release | Empty the preset's `exclude_filter` | `is in a debug/ folder` |

## Suspect the check first

When a check fails on its first real use, the check is as likely to be wrong as the game.

1. Work out the expected result by hand from the raw log or `trace.jsonl`.
2. If the check is wrong, fix the check and leave the game alone.
3. Change one value in the real trace and confirm the fixed check still fails.

Never loosen a check just to make a failure go away.
