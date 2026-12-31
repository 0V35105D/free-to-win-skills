// Pure verdict logic: no browser, no network, no dependencies.
// A missing or malformed field always fails; absent evidence is never a pass.
import { inflateSync } from "node:zlib";

export const MIN_LIVE_SECONDS = 5;

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const PNG_CHANNELS = { 0: 1, 2: 3, 4: 2, 6: 4 };

/** Decode an 8-bit, non-interlaced PNG (what Chromium writes) to raw pixels. */
export function decodePng(png) {
  if (!Buffer.isBuffer(png) || !png.subarray(0, 8).equals(PNG_SIGNATURE)) throw new Error("not a PNG");
  let header;
  const idat = [];
  for (let at = 8; at < png.length; ) {
    const length = png.readUInt32BE(at);
    const type = png.toString("latin1", at + 4, at + 8);
    const body = png.subarray(at + 8, at + 8 + length);
    if (type === "IHDR") header = body;
    else if (type === "IDAT") idat.push(body);
    at += 12 + length;
  }
  if (!header) throw new Error("PNG has no header");
  const width = header.readUInt32BE(0);
  const height = header.readUInt32BE(4);
  const channels = PNG_CHANNELS[header[9]];
  if (header[8] !== 8 || !channels || header[12] !== 0) throw new Error("unsupported PNG format");

  const raw = inflateSync(Buffer.concat(idat));
  const stride = width * channels;
  if (raw.length !== (stride + 1) * height) throw new Error("PNG has the wrong amount of pixel data");
  const pixels = Buffer.alloc(stride * height);
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)];
    for (let x = 0; x < stride; x++) {
      const left = x >= channels ? pixels[y * stride + x - channels] : 0;
      const up = y > 0 ? pixels[(y - 1) * stride + x] : 0;
      const upLeft = x >= channels && y > 0 ? pixels[(y - 1) * stride + x - channels] : 0;
      let predicted = 0;
      if (filter === 1) predicted = left;
      else if (filter === 2) predicted = up;
      else if (filter === 3) predicted = (left + up) >> 1;
      else if (filter === 4) {
        const p = left + up - upLeft;
        const [a, b, c] = [Math.abs(p - left), Math.abs(p - up), Math.abs(p - upLeft)];
        predicted = a <= b && a <= c ? left : b <= c ? up : upLeft;
      } else if (filter !== 0) throw new Error("unknown PNG filter");
      pixels[y * stride + x] = raw[y * (stride + 1) + 1 + x] + predicted;
    }
  }
  return { width, height, channels, pixels };
}

/** True when the picture is one flat colour. A 2px border is ignored: scaled canvases can bleed at the edge. */
export function isBlankPng(png) {
  const { width, height, channels, pixels } = decodePng(png);
  const inset = Math.min(width, height) > 8 ? 2 : 0;
  const at = (x, y) => (y * width + x) * channels;
  const first = pixels.subarray(at(inset, inset), at(inset, inset) + channels);
  for (let y = inset; y < height - inset; y++) {
    for (let x = inset; x < width - inset; x++) {
      if (first.compare(pixels, at(x, y), at(x, y) + channels) !== 0) return false;
    }
  }
  return true;
}

/**
 * samples: [{ run, late, png }] in capture order, taken only while the scene was "play".
 * `run` changes whenever play was interrupted, so only frames of the same run are compared.
 * `late` marks captures begun after the minimum live time. Only two late frames that differ prove the canvas kept
 * moving: a slow machine may take so few captures that an earlier freeze falls between them.
 * Returns null (which fails the verdict) without that proof.
 */
export function isFrozen(samples) {
  let movedLate = false;
  for (let i = 1; i < samples.length; i++) {
    const [a, b] = [samples[i - 1], samples[i]];
    if (a.run !== b.run) continue;
    if (a.png.equals(b.png)) return true;
    movedLate ||= a.late && b.late;
  }
  return movedLate ? false : null;
}

/** Turn a browser report into { status, reasons }. Every reason starts with a stable rule name. */
export function judge(report) {
  const reasons = [];
  if (!Array.isArray(report.errors)) reasons.push("errors: not recorded");
  else for (const e of report.errors) reasons.push(`${e.kind}: ${e.message}`);

  if (!Array.isArray(report.failedRequests)) reasons.push("failedRequests: not recorded");
  else for (const r of report.failedRequests) reasons.push(`failedRequest: ${r.reason} ${r.url}`);

  if (!Array.isArray(report.scriptedFailures)) reasons.push("scripted: input checks did not finish");
  else for (const failure of report.scriptedFailures) reasons.push(`scripted: ${failure}`);

  if (!(report.liveSeconds >= MIN_LIVE_SECONDS)) {
    reasons.push(`liveSeconds: ${report.liveSeconds ?? "none"} is under ${MIN_LIVE_SECONDS}`);
  }
  if (!(report.liveTicks > 0)) reasons.push("liveTicks: the simulation did not advance in the live loop");
  if (report.blankFrame !== false) {
    reasons.push(report.blankFrame ? "blankFrame: the canvas is one flat colour" : "blankFrame: not assessed");
  }
  if (report.frozenFrame !== false) {
    reasons.push(
      report.frozenFrame ? "frozenFrame: the canvas did not change during active play" : "frozenFrame: not assessed",
    );
  }
  if (!report.screenshot) reasons.push("screenshot: none captured");
  return { status: reasons.length === 0 ? "PASS" : "FAIL", reasons };
}
