// Browser check for a built prototype: node verify_browser.mjs [projectDir]
// Exit 0 PASS, 1 FAIL, 2 NOT ASSESSED (no build, no Playwright or no Chromium).
import { createReadStream } from "node:fs";
import { access, mkdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { MIN_LIVE_SECONDS, isBlankPng, isFrozen, judge } from "./verdict.mjs";

const DEADLINE_MS = 90_000;
const SAMPLE_GAP_MS = 400;
// How long a slow machine may take to get the frames that isFrozen needs.
const MAX_LIVE_MS = 30_000;
// Hide everything except the canvas, so a moving HUD cannot mask a dead canvas.
const CANVAS_ONLY = "* { visibility: hidden !important } canvas { visibility: visible !important }";
const MIME = {
  ".css": "text/css",
  ".glb": "model/gltf-binary",
  ".html": "text/html; charset=utf-8",
  ".jpg": "image/jpeg",
  ".js": "text/javascript",
  ".json": "application/json",
  ".mp3": "audio/mpeg",
  ".ogg": "audio/ogg",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".txt": "text/plain; charset=utf-8",
  ".wasm": "application/wasm",
  ".wav": "audio/wav",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
};

/** Serve a folder on a free loopback port, inside this process. */
export async function serveStatic(rootDir) {
  const root = resolve(rootDir);
  const server = createServer(async (req, res) => {
    try {
      const path = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
      const file = resolve(join(root, path.endsWith("/") ? `${path}index.html` : path));
      if (!file.startsWith(root + sep) || !(await stat(file)).isFile()) throw new Error("not found");
      res.writeHead(200, { "content-type": MIME[extname(file).toLowerCase()] ?? "application/octet-stream" });
      createReadStream(file).on("error", () => res.destroy()).pipe(res);
    } catch {
      res.writeHead(404).end();
    }
  });
  await new Promise((done, fail) => server.once("error", fail).listen(0, "127.0.0.1", done));
  return {
    url: `http://127.0.0.1:${server.address().port}`,
    close: () =>
      new Promise((done) => {
        server.close(done);
        server.closeAllConnections();
      }),
  };
}

function watch(page, report) {
  page.on("pageerror", (e) => report.errors.push({ kind: "pageerror", message: String(e?.message ?? e) }));
  page.on("console", (m) => {
    if (m.type() === "error") report.errors.push({ kind: "console.error", message: m.text() });
  });
  page.on("crash", () => report.errors.push({ kind: "crash", message: "the page crashed" }));
  page.on("response", (r) => {
    if (r.status() >= 400) report.failedRequests.push({ url: r.url(), reason: `HTTP ${r.status()}` });
  });
  page.on("requestfailed", (r) => {
    report.failedRequests.push({ url: r.url(), reason: r.failure()?.errorText ?? "failed" });
  });
}

async function openPage(browser, url, report) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  page.setDefaultTimeout(10_000);
  watch(page, report);
  await page.goto(url, { waitUntil: "load" });
  const missing = await page.evaluate(() => {
    const g = window.game;
    if (!g) return ["window.game"];
    const bad = ["press", "hold", "step"].filter((k) => typeof g[k] !== "function");
    if (typeof g.scene !== "string") bad.push("scene");
    if (typeof g.state?.tick !== "number") bad.push("state.tick");
    return bad;
  });
  if (missing.length) throw new Error(`window.game contract is missing: ${missing.join(", ")}`);
  return page;
}

/** Replay an input log in a fresh page with the live loop off. */
async function replay(browser, base, log, events, report) {
  const page = await openPage(browser, `${base}/?manual=1&seed=${log.seed}`, report);
  const result = await page.evaluate(
    ({ ticks, events }) => {
      const g = window.game;
      const from = g.state.tick;
      let played = false;
      for (let t = 0; t < ticks; t++) {
        for (const e of events) {
          if (e.tick !== t) continue;
          if (e.kind === "press") g.press(e.action);
          else g.hold(e.action, e.kind === "down");
        }
        g.step(1);
        played ||= g.scene === "play";
      }
      return { advanced: g.state.tick - from, played, state: JSON.stringify(g.state) };
    },
    { ticks: log.ticks, events },
  );
  await page.close();
  return result;
}

async function scriptedChecks(browser, base, log, report) {
  const failures = [];
  const first = await replay(browser, base, log, log.events, report);
  const second = await replay(browser, base, log, log.events, report);
  const startOnly = await replay(browser, base, log, log.events.slice(0, 1), report);
  if (first.advanced !== log.ticks) failures.push(`step(1) x ${log.ticks} advanced ${first.advanced} ticks`);
  if (!first.played) failures.push('the input log never reached scene "play"');
  if (first.state !== second.state) failures.push("same seed and input log gave two different end states");
  if (first.state === startOnly.state) failures.push("input after the first event changed nothing");
  report.scriptedFailures = failures;
}

/** Real-time loop, no ?manual=1: the page has to advance and redraw on its own. */
async function liveLoop(browser, base, log, screenshotPath, report) {
  const page = await openPage(browser, `${base}/?seed=${log.seed}`, report);
  const start = log.events[0].action;
  const holds = [...new Set(log.events.filter((e) => e.kind === "down").map((e) => e.action))];
  const probe = () => page.evaluate(() => ({ scene: window.game.scene, tick: window.game.state.tick }));
  const press = () => page.evaluate((a) => window.game.press(a), start);
  const canvas = page.locator("canvas").first();

  await press();
  await page.waitForFunction(() => window.game.scene === "play");
  const began = performance.now();
  const firstTick = (await probe()).tick;
  const samples = [];
  let run = 0;
  let held;
  const elapsed = () => performance.now() - began;
  const isLate = () => elapsed() >= MIN_LIVE_SECONDS * 1000;
  const needsMore = () => !isLate() || (isFrozen(samples) === null && elapsed() < MAX_LIVE_MS);
  for (let i = 0; needsMore(); i++) {
    const late = isLate();
    const before = await probe();
    if (before.scene !== "play") {
      run++;
      await press();
      await page.waitForTimeout(50);
      continue;
    }
    const png = await canvas.screenshot({ style: CANVAS_ONLY });
    if (!report.screenshot && samples.length > 0) {
      await page.screenshot({ path: screenshotPath });
      report.screenshot = screenshotPath;
    }
    if ((await probe()).scene === "play") samples.push({ run, png, late });
    if (held) await page.evaluate((a) => window.game.hold(a, false), held);
    held = holds[i % holds.length];
    if (held) await page.evaluate((a) => window.game.hold(a, true), held);
    await page.waitForTimeout(SAMPLE_GAP_MS);
  }
  report.liveTicks = (await probe()).tick - firstTick;
  report.liveSeconds = Number((elapsed() / 1000).toFixed(2));
  report.blankFrame = samples.length ? samples.some((s) => isBlankPng(s.png)) : null;
  report.frozenFrame = isFrozen(samples);
}

const firstLine = (e) => String(e?.message ?? e).split("\n")[0];

async function attempt(report, phase) {
  try {
    await phase();
  } catch (e) {
    report.errors.push({ kind: "harness", message: firstLine(e) });
  }
}

/** Launch what the project's own Playwright provides, or explain what is missing. */
async function prepare(projectDir) {
  const dist = join(projectDir, "dist");
  await access(join(dist, "index.html")).catch(() => {
    throw new Error("dist/index.html is missing: run `npm run build` first");
  });
  const log = JSON.parse(await readFile(join(projectDir, "verify.input.json"), "utf8"));
  if (!(log.ticks > 0) || !(log.events?.length >= 2) || log.events[0].kind !== "press") {
    throw new Error("verify.input.json needs ticks > 0 and a start press followed by at least one gameplay input");
  }
  const { chromium } = createRequire(join(projectDir, "package.json"))("@playwright/test");
  // Software rendering gives the same result with or without a GPU.
  const args = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"];
  const browser = await chromium.launch({ args }).catch((e) => {
    throw new Error(`Chromium did not start (try \`npx playwright install chromium --only-shell\`): ${firstLine(e)}`);
  });
  return { dist, log, browser };
}

export async function main(projectDir = process.cwd()) {
  projectDir = resolve(projectDir);
  const outDir = join(projectDir, "artifacts");
  const reportPath = join(outDir, "verify-report.json");
  const screenshotPath = join(outDir, "verify.png");
  const report = {
    status: "NOT ASSESSED",
    reasons: [],
    errors: [],
    failedRequests: [],
    scriptedFailures: null,
    liveSeconds: null,
    liveTicks: 0,
    blankFrame: null,
    frozenFrame: null,
    screenshot: null,
  };
  await mkdir(outDir, { recursive: true });
  await Promise.all([reportPath, screenshotPath].map((p) => rm(p, { force: true })));

  let exitCode = 2;
  let ready;
  try {
    ready = await prepare(projectDir);
  } catch (e) {
    report.reasons.push(firstLine(e));
  }
  if (ready) {
    const { dist, log, browser } = ready;
    let server;
    let timer;
    try {
      server = await serveStatic(dist);
      // A page stuck in an endless loop never answers, so the whole check has a deadline.
      const deadline = new Promise((_, fail) => {
        timer = setTimeout(() => fail(new Error(`no answer within ${DEADLINE_MS / 1000}s`)), DEADLINE_MS);
      });
      const checks = async () => {
        await attempt(report, () => scriptedChecks(browser, server.url, log, report));
        await attempt(report, () => liveLoop(browser, server.url, log, screenshotPath, report));
      };
      await attempt(report, () => Promise.race([checks(), deadline]));
      Object.assign(report, judge(report));
      exitCode = report.status === "PASS" ? 0 : 1;
    } finally {
      clearTimeout(timer);
      await browser.close();
      await server?.close();
    }
  }
  if (report.screenshot) report.screenshot = "artifacts/verify.png";
  await writeFile(reportPath, `${JSON.stringify(report, null, 2)}\n`);
  console.log(`${report.status}: ${reportPath}`);
  for (const reason of report.reasons) console.error(`- ${reason}`);
  return exitCode;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = await main(process.argv[2]);
}
