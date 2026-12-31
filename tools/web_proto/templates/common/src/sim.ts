// Pure simulation: no DOM, no clock, no Math.random. Same seed and inputs give the same state.
import { CONFIG, STEP_SECONDS } from "./config";
import { mulberry32 } from "./rng";

export type Scene = "title" | "play" | "lose";
export type Action = "start" | "left" | "right";

export interface Input {
  /** Actions pressed since the previous step. */
  pressed: ReadonlySet<Action>;
  /** Actions currently held down. */
  held: ReadonlySet<Action>;
}

export interface Point {
  x: number;
  y: number;
}

export interface GameState {
  scene: Scene;
  /** Steps since page load, in every scene. Never resets. */
  tick: number;
  /** Steps survived in the current run. */
  runTicks: number;
  seed: number;
  rng: number;
  player: Point;
  hazards: Point[];
  spawnTicks: number;
}

export function createState(seed: number): GameState {
  const { width, height } = CONFIG.world;
  return {
    scene: "title",
    tick: 0,
    runTicks: 0,
    seed,
    rng: seed,
    player: { x: width / 2, y: height - CONFIG.player.size },
    hazards: [],
    spawnTicks: 0,
  };
}

export function step(state: GameState, input: Input): void {
  state.tick++;
  if (state.scene !== "play") {
    if (input.pressed.has("start")) Object.assign(state, createState(state.seed), { scene: "play", tick: state.tick });
    return;
  }
  state.runTicks++;
  movePlayer(state.player, input);
  moveHazards(state);
  const reach = (CONFIG.player.size + CONFIG.hazard.size) / 2;
  const hit = state.hazards.some(
    (h) => Math.abs(h.x - state.player.x) < reach && Math.abs(h.y - state.player.y) < reach,
  );
  if (hit) state.scene = "lose";
}

function movePlayer(player: Point, { pressed, held }: Input): void {
  // Counting fresh presses keeps taps that are shorter than one step.
  const active = (action: Action) => Number(held.has(action) || pressed.has(action));
  const half = CONFIG.player.size / 2;
  const x = player.x + (active("right") - active("left")) * CONFIG.player.speed * STEP_SECONDS;
  player.x = Math.min(CONFIG.world.width - half, Math.max(half, x));
}

function moveHazards(state: GameState): void {
  const { size, fallSpeed, spawnEvery } = CONFIG.hazard;
  if (state.spawnTicks <= 0) {
    state.hazards.push({ x: size / 2 + mulberry32(state) * (CONFIG.world.width - size), y: -size / 2 });
    state.spawnTicks = Math.round(spawnEvery / STEP_SECONDS);
  }
  state.spawnTicks--;
  for (const hazard of state.hazards) hazard.y += fallSpeed * STEP_SECONDS;
  state.hazards = state.hazards.filter((h) => h.y < CONFIG.world.height + size / 2);
}
