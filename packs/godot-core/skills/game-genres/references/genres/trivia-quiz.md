# Genre: trivia-quiz

> Answer factual questions against a clock or other players

- **Family:** Puzzles and words
- **Matches:** trivia, quiz show, buzzer game
- **Camera:** `static`, the question and answer choices fill the screen.
- **Online:** The first slice is a quiz on one screen, played alone or by friends taking turns. Phone
  controllers, remote contestants and hosted live shows need a server.
- **Sources:** keys such as `[s01]` resolve in [sources.md](../sources.md)

Keep large authored content for later: a first slice uses a short, prepared set of questions with checked
answers.

## Defaults

- **choose-an-answer**: Present a question with answer alternatives to choose from. Why: the player can answer
  by recognising the fact, without a typing test. Break it when: recalling the answer without prompts is the
  challenge. [s27]
- **time-to-think**: Give each question an answer timer suited to its complexity. Why: a harder question needs
  room for thought. Break it when: the pitch is an untimed practice quiz. [s28]

## Feel

- **answer-reveal**: Show the correct answer after the question resolves. Why: uncertainty turns into
  confirmation or something learned. Break it when: answers stay hidden until a connected set of questions is
  finished. [s29]
- **answer-sounds**: Use distinct sounds for correct and incorrect answers, with a sound toggle. Why: the
  result is heard as well as read. Break it when: the quiz is deliberately silent. [s30]
- **finish-with-score**: End the quiz on the player's final score. Why: the session has a clear result to
  react to. Break it when: the quiz is for practice without scoring. [s31]

## Feel variants

- **quickfire**: Quick recall: an answer clock keeps each question moving toward its reveal. [s28], [s29]
- **reflective**: Thoughtful recall: remove the timer and give the player time to consider the alternatives.
  [s32]

## Pitch choices

- **Answering:** choose from written options (default) · type an answer · buzz in before local opponents.
- **Who plays:** play alone (default) · local players take turns · local teams discuss an answer · remote
  players, later.
- **Stakes:** a score at the end (default) · practice without points · wrong answers lead to a separate
  minigame, later.
- **Tone:** a plain quiz (default) · a comic host · a themed game show.
- **Feeling:** the player feels capable by recalling an answer before the reveal confirms it ([s29]).

## Later systems

- **Small follow-up:** Local buzzers and team turns
- **A system of its own:** Typed answers with spelling and phrasing alternatives · Elimination minigames and a
  comeback finale
- **More of what is there:** More topics, difficulty bands and fresh question sets · Spoken hosting and jokes
  tied to answers
- **Needs a server:** Phone controllers, remote matches and live shows

## In a mashup

The quiz leads questions, accepted answers and the reveal. A party half leads joining and round scores. A
horror half leads the host and consequences. An adventure half supplies places and topics. A word half leads
spelling when answers are typed; factual knowledge and spelling need separate rules so the player knows what
the question tests.
