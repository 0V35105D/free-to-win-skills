# Contributing

Read [AGENTS.md](AGENTS.md) first: its rules apply to people and agents alike.

## Run the tests

```bash
python3 -m unittest discover -s evals -p 'test_*.py' -v
```

The full run needs Linux, Godot 4.8, Blender 5.3, Material Maker 1.8, ffmpeg, Node.js, the Python packages in the `art2d`
group of `pyproject.toml`, and a display. CI runs the modules that need none of the engines. Say in your pull request
which modules you ran and which you could not.

## Material recipes

- Author the graph yourself, from the real material or a reference whose licence allows it. Do not rebuild someone
  else's tutorial or asset.
- It must validate with no notes and bake at 1024 px with the verdict `SHIP`.

## Code from other projects

MIT, Apache-2.0, or BSD only. Record the source, commit, and full licence in [THIRD-PARTY.md](THIRD-PARTY.md) in the same
pull request.
