# Economy model

Fill in only the tables the game has. Every number is either *measured* (name the file) or *(guessed)*.

## 1. What it is for

One line each: which behaviour the economy rewards, and which behaviour it must not reward.

## 2. Resources

| Resource | Kind | Earned per hour | Spent per hour | Cap | Buys |
|---|---|---|---|---|---|
| gold | soft | | | none | |
| ore | material | | | bag size | |
| experience | progress | | | none | levels only |

- Every resource needs a source **and** a sink. Experience counts as spent when a level takes it.
- Two resources that buy the same things are one resource: merge them or give each its own use.

## 3. Sources and sinks

| Source or sink | Resource | Amount | How often per hour | Condition |
|---|---|---|---|---|

- Rate = amount × how often **an average player** does it, not how often it is possible.
- Mark what repeats and what happens once. One-time rewards don't belong in an hourly rate.
- Prefer sinks the player wants (choice, comfort, looks) to sinks that punish (repair, tax). Punishing sinks hit the
  weakest players first.

## 4. Targets

| Target | Value | Reason |
|---|---|---|
| Time to the first purchase that matters | | spending should be felt early |
| Spent per unit earned, mid-game | 0.7 to 0.9 *(starting point)* | a small surplus feels generous; above 1 the player runs dry |
| Time between two purchases worth making | | longer than a session means nothing to look forward to |

## 5. Curves

- **Experience for level n:** write the formula, for example `100 * n^1.5`, and a table for levels 1, 5, 10 and 20 with the
  need, the running total and the minutes it takes at that level's income. Check the table against the formula: a
  hand-written row that disagrees is the most common fault in such a sheet.
- **Prices per tier:** formula, and how many minutes of income each tier costs. The minutes should rise slowly; the price alone
  says nothing.

## 6. Loot

| Item | Chance | Guarantee after | Expected tries | Useless when |
|---|---|---|---|---|

- Chances of one table add up to 1, counting "nothing".
- Expected tries with a guarantee is `(1 - (1 - p)^N) / p`; `balance.py pity` computes it, with the share of players who need
  the guarantee, `(1 - p)^(N - 1)`. A share above a third means the guarantee is the real drop rate.
- Every drop keeps some use at every stage: sell, break down or feed into something.

## 7. Calculator input

```json
{"resources": {"gold": {"sources": {"quests": 300, "drops": 120}, "sinks": {"shop": 280, "travel": 40}, "sink_ratio": [0.7, 0.9]},
               "ore": {"sources": {"mine": 60}},
               "bar": {"sinks": {"forge": 20}}},
 "conversions": {"smelt": {"in": {"ore": 2}, "out": {"bar": 1}}}}
```

`balance.py economy` flags a resource without source or sink and a loop that returns more than it takes. List **every**
conversion, buying and selling included: the loop is usually between two shops. Recipes with several inputs that form a
loop come back as `NOT ASSESSED`; work those out by hand.

## 8. Fair play

- Say the drop chances where the player decides. Guarantees on anything bought with money.
- No power for money in a game where players compete. No timer that punishes sleeping.
- When money is involved, ask the user which country's rules apply. That is not something to guess.

## Health checks once people play

| Signal | Look into it when |
|---|---|
| Median wealth per level | far from the model in either direction |
| Share of players at a cap | above 10 % |
| Items nobody buys | any, after a week |
| The richest strategy per hour | twice the second best |
