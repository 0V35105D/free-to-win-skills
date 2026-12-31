# Quote and submit

## Who runs what

| Command | Who | Cost |
| --- | --- | --- |
| `class1.py quote ...` | agent or user | free, offline |
| `class1.py submit <quote_id>` | user only | spends money or quota |
| `class1.py prices` | user | free, offline |
| `class1.py verify-ledger` | user | free, offline |
| `class1.py sync-disclosure` | user | free, offline |

The Class-1 guard blocks every subcommand except `quote` for agents, including the free ones. Ask the user to run them.

## User terminal setup

In a normal terminal, outside any agent session, at the game project's root:

1. Check that `git diff -- tools/media_router` is empty. `submit` runs that code with your key.
2. Set the spending cap. It covers everything this project's ledger has ever committed, not one quote:
   `export FTW_CLASS1_CAP_USD=10` or, for quota CLIs, `export FTW_CLASS1_CAP_CALLS=20`.
3. Load the provider's key into this terminal only: `OPENAI_API_KEY`, `FAL_KEY`, or `MESHY_API_KEY`. Use a prepaid or
   capped key. Never put it in the repository, a `.env` file, or a shell profile an agent inherits.
4. Run `python3 tools/media_router/class1.py submit <quote_id>`. It prints the plan and starts right away.
5. Commit `media_ledger.jsonl`, `media_quotes/`, and `docs/ai-assets.md`.

## What submit does

1. Rebuilds the plan from the current files and prices, and compares it with the quote.
2. Reserves the worst case in the ledger, under a lock, and flushes it to disk.
3. Sends each take once. It never repeats a paid request.
4. Saves the provider's task ID before the first poll.
5. Replaces the reservation with the actual charge, or with the worst case when the provider reports none.

## Refusals (exit 2, nothing sent)

| Message | What to do |
| --- | --- |
| `needs a person at an interactive terminal`, `never runs in a remote session` | The user runs it locally |
| `expired`, `already used`, `no longer matches` | Make a new quote |
| `cap breach` | The user raises the cap or drops the request |
| `price table ... is stale` | A person re-checks the price pages and updates `prices.py` |
| `no price for` | Choose a model and options that `prices` lists |
| `ledger is corrupt`, `missing` | Restore `media_ledger.jsonl` from git; never start a new one |

## Sent but not completed (exit 3)

| Status | Charged against the cap | Next step |
| --- | --- | --- |
| `rejected` | nothing | Fix the cause, then make a new quote |
| `failed` | what the provider reported, else the worst case for that take | Read the error before quoting again |
| `partial` | the takes that ran | Quote only what is still missing |
| `ambiguous` | the full reservation | Look up the task ID on the provider's dashboard first |
| `paid, not saved` | the actual charge | Download the file from the provider's dashboard before its link expires |
