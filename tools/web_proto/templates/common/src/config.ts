/** The simulation always advances in steps of this length, whatever the display does. */
export const STEP_SECONDS = 1 / 60;

/** Every tuning value lives here. Distances in pixels, speeds in pixels per second, times in seconds. */
export const CONFIG = {
  seed: 7,
  /** Only used to convert to meters: for 3D rendering and for the Godot handoff. */
  pixelsPerMeter: 32,
  world: { width: 640, height: 360 },
  player: { size: 24, speed: 260 },
  hazard: { size: 28, fallSpeed: 180, spawnEvery: 0.6 },
};
