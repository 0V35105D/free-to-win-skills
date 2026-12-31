import { CONFIG, STEP_SECONDS } from "./config";
import { createRenderer } from "./render";
import { createState, step, type Action, type GameState, type Scene } from "./sim";

/** Test hook. See the window.game contract in the game-web-proto skill. */
export interface GameHook {
  readonly scene: Scene;
  readonly state: GameState;
  press(action: Action): void;
  hold(action: Action, down?: boolean): void;
  step(count?: number): void;
}

declare global {
  interface Window {
    game: GameHook;
  }
}

const KEYS: Partial<Record<string, Action>> = {
  Enter: "start",
  Space: "start",
  ArrowLeft: "left",
  KeyA: "left",
  ArrowRight: "right",
  KeyD: "right",
};
const MESSAGES: Record<Scene, string> = {
  title: "Dodge the falling blocks. Press Enter or Space to start.",
  play: "",
  lose: "Hit! Press Enter or Space to try again.",
};

const params = new URLSearchParams(location.search);
const state = createState(Number(params.get("seed") ?? CONFIG.seed) >>> 0);
const held = new Set<Action>();
const pressed = new Set<Action>();

const render = createRenderer(document.querySelector<HTMLCanvasElement>("#game")!);
const score = document.querySelector<HTMLElement>("#score")!;
const message = document.querySelector<HTMLElement>("#message")!;

function draw(): void {
  render(state);
  score.textContent = `${(state.runTicks * STEP_SECONDS).toFixed(1)} s`;
  if (message.textContent !== MESSAGES[state.scene]) message.textContent = MESSAGES[state.scene];
}

function advance(count: number): void {
  for (let i = 0; i < count; i++) {
    step(state, { held, pressed });
    pressed.clear();
  }
}

window.game = {
  get scene() {
    return state.scene;
  },
  get state() {
    return structuredClone(state);
  },
  press(action) {
    pressed.add(action);
  },
  hold(action, down = true) {
    if (down) held.add(action);
    else held.delete(action);
  },
  step(count = 1) {
    advance(count);
    draw();
  },
};

addEventListener("keydown", (event) => {
  const action = KEYS[event.code];
  if (!action || event.ctrlKey || event.metaKey || event.altKey) return;
  event.preventDefault();
  if (event.repeat) return;
  window.game.press(action);
  window.game.hold(action);
});
addEventListener("keyup", (event) => {
  const action = KEYS[event.code];
  if (action) window.game.hold(action, false);
});
addEventListener("blur", () => held.clear());

draw();
if (!params.has("manual")) {
  let last = performance.now();
  let owed = 0;
  const frame = (now: number) => {
    // After a long pause, catch up at most a quarter second.
    owed += Math.min(Math.max(now - last, 0) / 1000, 0.25);
    last = now;
    const steps = Math.floor(owed / STEP_SECONDS);
    owed -= steps * STEP_SECONDS;
    advance(steps);
    draw();
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}
