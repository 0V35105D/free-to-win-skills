# Process Fallback (When Reticle Is Absent)

Use this minimal workflow only when Reticle is not installed (for example, in a cloud session without plugins). When Reticle is present, Reticle owns the process.

1. Agree on the goal, constraints, and acceptance checks before editing code.
2. For logic changes, write a failing automated test first, run it, implement the smallest full change, and confirm green.
3. For feel, visual, shader, or audio changes, record a Named Evidence Gate under `docs/evidence/<date>-<slug>/` (`build_sha`, `seed`, `input_script`, captures, `verdict.md`). Only the user can pass a feel gate.
4. Keep status only in `STATUS.md`, `HANDOFF.md` (<80 lines), `MODLOG.md`, and `CONTEXT.md`; do not create extra status files.
5. Never run paid Class-1 APIs directly — generate an offline `class1.py quote` and ask the user to run `class1.py submit <quote_id>`.
6. End every task with exact commands run, pass counts, and one explicit line stating anything skipped or not verified.
