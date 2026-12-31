# Ledger and disclosure

## `media_ledger.jsonl`

One JSON object per line, append-only. Each line stores the hash of the line before it, so an edited, removed, or
reordered line stops every later command.

| Event | Records |
| --- | --- |
| `genesis` | start of the project's ledger |
| `reserve` | quote, provider, model, prompt hash, and the worst case |
| `task` | the provider's task ID, saved before the first poll |
| `output` | saved file and its SHA-256 |
| `reconcile` | final status and charge |

A quote with no `reconcile` line was interrupted. Its full reservation keeps counting against the cap.

The chain catches accidents and partial edits. It cannot catch someone who rewrites the whole file or cuts lines off its
end, so commit it after every submit and treat a ledger diff that removes lines as a problem.

The ledger never holds prompts, keys, or download links. Prompts are in `media_quotes/`; keep private details out of them.

## `docs/ai-assets.md`

`submit` and `sync-disclosure` refresh one table in this file, finding columns by name.

- **Generated, overwritten on every sync:** `Quote ID`, `Date`, `Provider`, `Model`, `Operation`, `Prompt SHA-256`,
  `Cost`, `Status`, `Files`. Do not rename or delete them.
- **Yours, never touched:** `Used in`, `Human edits`, any column you add, any row whose quote ID is not in the ledger, and
  all text outside the table. Column order is free. Write `|` inside a cell as `\|`.

For each asset that ships, record where it is used and what a person changed. Storefronts may ask for both. Check the
provider's current terms for commercial use; paying for an asset does not settle that by itself.
