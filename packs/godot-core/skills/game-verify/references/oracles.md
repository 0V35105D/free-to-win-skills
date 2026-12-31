# Oracles

An oracle is the cheapest mechanical check suited to a kind of failure. Start at the top and stop at the first one that
could catch yours.

| Kind of failure | Oracle | What it can't see |
| --- | --- | --- |
| Parse error, missing type, failed import | `scripts/check.sh` | Logic |
| Broken scene, resource or shader | `scripts/check.sh` loads each one, instantiates scenes and compiles shaders | Errors only a real GPU driver gives |
| Runtime error | Engine error counter in `run.gd`, plus the log scan in `check.sh` | Code no test reaches |
| Game rule or number | A `test_*` method | Whether the rule is the right one |
| Saving and loading | Save, load, compare every field | Old save versions, unless you keep one as a test file |
| Same seed, different result | Run twice with one seed and compare `trace.jsonl` | Differences between computers |
| Leaks, slow drift, balance | A long `--headless --fixed-fps 60` run | Real-time speed |
| Input, buttons, scene changes | Command-file driver | Real devices, focus, window manager |
| How it looks | `scripts/capture.sh`, with the image opened | Movement, timing |
| Debug code in a release | `scripts/scan-pack.py` on the exported pack | Encrypted packs. It fails on those instead of guessing. |
| Fun, feel, clarity | The user | |

## Limits worth stating in a report

- **`check.sh`** loads scenes but doesn't add them to the tree, so `_ready()` runs only in tests and in the driver.
- **`capture.sh`** runs on the real renderer inside `gamescope`, then saves the game window's own pixels. It doesn't show
  what a desktop adds around or over the window.
- **The blank test** only catches a frame of one colour. A wrong scene with one visible button passes it.
- **`scan-pack.py`** needs Python 3.14 to search inside compressed scripts. Older versions still check every file name,
  print `NOT VERIFIED` for the rest, and exit `2` instead of reporting clean.
- **The driver** with `--headless` proves logic and wiring, never looks.

## Labels

| Label | Meaning |
| --- | --- |
| `source read` | You read it. Nothing ran. |
| `synthetic test` | It ran on a test scene or a fake service. |
| `real run` | The real build ran and you inspected its output. |

Only `real run` supports "works", and only for that scenario.

## Verdicts

`FAIL > NOT ASSESSED > PASS_WITH_NOTES > PASS`

A report takes the worst verdict of its parts. A tool that is missing, a file that wasn't produced or a check that never
started is `NOT ASSESSED`. Zero checks run is a `FAIL`.
