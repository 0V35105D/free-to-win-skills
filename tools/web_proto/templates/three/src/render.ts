import * as THREE from "three";
import { CONFIG } from "./config";
import type { GameState, Point } from "./sim";

// The simulation stays in pixels with y down. Only this file converts to meters with y up.
const PPM = CONFIG.pixelsPerMeter;

function boxMesh(size: number, color: string): THREE.Mesh {
  const side = size / PPM;
  return new THREE.Mesh(new THREE.BoxGeometry(side, side, side), new THREE.MeshStandardMaterial({ color }));
}

function place(mesh: THREE.Mesh, { x, y }: Point): void {
  mesh.position.set((x - CONFIG.world.width / 2) / PPM, (CONFIG.world.height / 2 - y) / PPM, 0);
}

export function createRenderer(canvas: HTMLCanvasElement): (state: GameState) => void {
  const { width, height } = CONFIG.world;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setSize(width, height, false);

  const scene = new THREE.Scene();
  const sky = new THREE.Color("#1d2430");
  const loseSky = new THREE.Color("#3a1c26");
  const camera = new THREE.PerspectiveCamera(50, width / height, 0.1, 100);
  // Far enough back that the whole world height fits at z = 0.
  camera.position.z = height / PPM / 2 / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const sun = new THREE.DirectionalLight("#ffffff", 3);
  sun.position.set(3, 5, 8);
  const player = boxMesh(CONFIG.player.size, "#6ad1ff");
  scene.add(new THREE.AmbientLight("#ffffff", 1), sun, player);

  const hazards: THREE.Mesh[] = [];

  return (state) => {
    scene.background = state.scene === "lose" ? loseSky : sky;
    place(player, state.player);
    while (hazards.length < state.hazards.length) {
      const mesh = boxMesh(CONFIG.hazard.size, "#ff7a59");
      hazards.push(mesh);
      scene.add(mesh);
    }
    hazards.forEach((mesh, i) => {
      const hazard = state.hazards[i];
      mesh.visible = hazard !== undefined;
      if (hazard) place(mesh, hazard);
    });
    renderer.render(scene, camera);
  };
}
