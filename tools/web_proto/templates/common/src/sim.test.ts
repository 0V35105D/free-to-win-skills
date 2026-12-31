import { expect, test } from "vitest";
import { CONFIG, STEP_SECONDS } from "./config";
import { mulberry32 } from "./rng";
import { createState, step, type Action, type GameState } from "./sim";

function run(state: GameState, steps: number, held: Action[] = [], pressed: Action[] = []): GameState {
  for (let i = 0; i < steps; i++) step(state, { held: new Set(held), pressed: new Set(i === 0 ? pressed : []) });
  return state;
}

const playing = (seed = 7) => run(createState(seed), 1, [], ["start"]);

test("mulberry32 matches its reference sequence", () => {
  const box = { rng: 1 };
  expect([mulberry32(box), mulberry32(box)]).toEqual([0.6270739405881613, 0.002735721180215478]);
});

test("the title waits for start", () => {
  expect(run(createState(7), 60, ["right"]).scene).toBe("title");
  expect(playing().scene).toBe("play");
});

test("same seed and input give the same state, another seed does not", () => {
  const spawned = (seed: number) => run(playing(seed), 30, ["right"]);
  expect(spawned(7)).toEqual(spawned(7));
  expect(spawned(7).hazards).not.toEqual(spawned(8).hazards);
});

test("the player moves at the configured speed and stays in the world", () => {
  const state = playing();
  const from = state.player.x;
  run(state, 6, ["right"]);
  expect(state.player.x - from).toBeCloseTo(CONFIG.player.speed * 6 * STEP_SECONDS);
  state.player.x = CONFIG.world.width;
  run(state, 1, ["right"]);
  expect(state.player.x).toBe(CONFIG.world.width - CONFIG.player.size / 2);
});

test("a tap shorter than one step still moves the player", () => {
  const state = playing();
  const from = state.player.x;
  expect(run(state, 1, [], ["left"]).player.x).toBeLessThan(from);
});

test("touching a hazard loses, and start begins a clean run", () => {
  const state = playing();
  state.hazards = [{ ...state.player }];
  expect(run(state, 1).scene).toBe("lose");
  const { tick, runTicks } = state;
  expect(run(state, 5)).toMatchObject({ scene: "lose", runTicks });
  run(state, 1, [], ["start"]);
  expect(state).toEqual({ ...playing(), tick: tick + 6 });
});
