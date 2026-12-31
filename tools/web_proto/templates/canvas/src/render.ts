import { CONFIG } from "./config";
import type { GameState, Point } from "./sim";

export function createRenderer(canvas: HTMLCanvasElement): (state: GameState) => void {
  const { width, height } = CONFIG.world;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("2D canvas is not available");

  const box = ({ x, y }: Point, size: number, color: string) => {
    ctx.fillStyle = color;
    ctx.fillRect(x - size / 2, y - size / 2, size, size);
  };

  return (state) => {
    ctx.fillStyle = state.scene === "lose" ? "#3a1c26" : "#1d2430";
    ctx.fillRect(0, 0, width, height);
    for (const hazard of state.hazards) box(hazard, CONFIG.hazard.size, "#ff7a59");
    box(state.player, CONFIG.player.size, "#6ad1ff");
  };
}
