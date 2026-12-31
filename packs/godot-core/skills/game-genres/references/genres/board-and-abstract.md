# Genre: board-and-abstract

> Chess, go and other board games, with an AI opponent

- **Family:** Cards and boards
- **Matches:** board game, chess, checkers, classic card games like solitaire or poker
- **Camera:** `static`, the board or table filling the window; `fixed` for a 3D board on a table.
- **Evidence:** thin; no source was found for lighting a piece's legal moves, taking a move back against the
  AI, or an AI that plays at the player's level.

A first slice is one full game against the AI, or one deal of a solo card game.

## Defaults

- **legal-moves**: Picking a piece or a card lights every place it may go, and an illegal drop slides back.
  Why: the player thinks about the plan, not about the rulebook. Break it when: learning the rules is the
  game, or both players want a bare board.
- **take-it-back**: Against the AI a move can be taken back until the AI has answered, and one step further on
  request. Why: a slip of the hand should not cost a long game. Break it when: a rated or timed match, where a
  touched piece moves.
- **fair-opponent**: The AI has a few named levels that differ in how far they look ahead, and it never sees
  hidden cards. Why: a loss teaches something only when the opponent played by the same rules. Break it when:
  two people share the board.

## Feel

- **read-the-board**: The AI moves after a short, steady pause, its move stays marked until you have moved,
  and a key lights your pieces under attack and the places it threatens. Why: the player sees what changed and
  what is coming, so a loss is a misread they could have seen. Break it when: an expert game with every aid
  off.
- **piece-snap**: A held piece lifts with a shadow, a drop a little off still lands in the nearest legal place
  with a click, and a capture knocks the taken piece aside with a heavier sound. Why: moving a piece feels
  like the real thing, and a sloppy drop is never a wrong move. Break it when: moves are typed or picked from
  a list.
- **count-up**: Where the game scores, the count plays out one item at a time, each a step higher in pitch on
  top of the usual pitch variation, and a solitaire's last cards fly home in a rising run. Why: the total
  builds where the player can follow it. Break it when: nothing is counted, a game won by one position, as
  chess is by checkmate.
- **game-end**: The end is shown on the board: the winning line lit or the beaten king tipped over, a short
  fanfare, then a rematch on one key. Why: the win lands, and the next game is a key away. Break it when: an
  endless solo game that never ends.

## Feel variants

- **classic**: Classic and deep: a known game at full size, a strong AI, time to think.
- **luck**: Luck and nerve: dice or a shuffled deck, the odds shown, a bet or a bluff.
- **calm**: Calm and solo: a patience game with no opponent and no clock, each move putting a little more in
  order.

## Pitch choices

- **The game:** a known game played by its rules, chess, draughts or reversi (default) · a new abstract game
  with a few simple rules · a classic card game, solitaire or poker.
- **Opponent:** an AI at a level the player picks, that makes small human mistakes (default) · no opponent, a
  solo game · two players taking turns on one device.
- **Luck:** none, a game of pure skill (default) · dice with the odds shown · hidden cards and bets.
- **What the player sees:** the board from above, `static` (default) · a 3D board on a table, `fixed`.
- **Feeling:** the player feels clever by seeing a few moves ahead and watching the plan work, because the
  board showed every threat and the AI played fair.

## Later systems

- **Small follow-up:** A hint that names the best move, and a review of the game after · A clock for each side
  · Variants and house rules · Rule-changing rewards for a master of the game
- **A system of its own:** An opening book and endgame tables for a strong AI · A board game inside a bigger
  game, found while exploring
- **More of what is there:** A book of set positions to solve
- **Needs a server:** Online play and a rating

## In a mashup

The board game leads the rules, the turn and the AI's move. A puzzle leads set positions with one answer, and
the board leads how they are played. An RPG or adventure half leads the world, and the board game is found in
it. A roguelike leads a run of games, with pieces won between them. A card battler leads a duel of built
decks, and the board leads the table.
