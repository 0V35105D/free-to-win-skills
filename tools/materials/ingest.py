"""Local tutorial video ingestion for Material Maker recipe & tip extraction (Class 0, offline)."""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from typing import Any

URL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
PLAYLIST_EXTENSIONS = {
    ".m3u", ".m3u8", ".pls", ".ffconcat", ".sdp", ".xspf", ".asx", ".wpl", ".smil",
    ".smi", ".mpd", ".ism", ".ismc", ".f4m", ".ram", ".wax", ".wvx",
}
UNSAFE_FORMATS = {
    "hls", "applehttp", "concat", "mpegurl", "sdp", "rtp", "rtsp", "rtmp", "http",
    "https", "crypto", "subfile", "pipe", "data", "dash",
}
PROBE_TIMEOUT = 30.0
FFMPEG_TIMEOUT = 120.0
# Container durations can be forged, so cap every count derived from them or from CLI options.
MAX_VIDEO_DURATION = 86400.0
MAX_OVERVIEW_TILES = 600
MAX_KEYFRAMES = 500
MAX_WINDOW_FRAMES = 500
# Smaller steps vanish when added to a timestamp, so the window would never advance.
MIN_WINDOW_INTERVAL = 1e-3
OVERVIEW_PAGE_COLS = 4
OVERVIEW_PAGE_TILES = 16
OVERVIEW_PAGE_TILE_WIDTH = 480
# Pillow warns about a possible decompression bomb when it opens an image larger than this.
MAX_MONTAGE_PIXELS = 89_478_485
# Rolling captions redraw without a pause; a phrase repeated after a longer gap was spoken again.
ROLLING_CUE_GAP = 0.1
TIMESTAMP_VTT_RE = re.compile(
    r"^\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})"
)
TAG_RE = re.compile(r"<[^>]+>")
SHOWINFO_PTS_RE = re.compile(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)")

# Privacy checks mirror evals/test_bundle.py so pool metadata stays repo-safe.
_UNIX_HOME_RE = re.compile(
    r"(?:/" + r"home|/" + r"Users)/[A-Za-z0-9._-]+|/" + r"root/(?!mm_renderer\b)(?:[a-z0-9._-][A-Za-z0-9._-]*"
    r"|(?:Documents|Desktop|Downloads|Library|Pictures|Videos|Music|Public|Templates|Projects|Work|Private|Secrets)\b"
    r"|[A-Z][A-Za-z0-9._-]*/[a-z0-9._-][A-Za-z0-9._-]*)"
)
_WINDOWS_USER_RE = re.compile(r"(?:[A-Z]:|\\{2,4}[^\\/\s\"']+)[\\/]{1,2}Users[\\/]{1,2}", re.IGNORECASE)
# Start-anchored for linear time; the domain is a lookahead so a skipped asset name (icon@2x.png) cannot hide an email.
_EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@(?=([A-Za-z0-9.-]+\.[A-Za-z]{2,}))")
_ASSET_SCALE_RE = re.compile(r"^@\d+x\.(?:png|jpe?g|webp|svg|avif|gif)$", re.IGNORECASE)
_API_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{8,}"
    r"|AIza[0-9A-Za-z_-]{10,}"
    r"|fal_(?:key_)?[A-Za-z0-9]{16,}"
    r"|msy_[A-Za-z0-9_-]{8,}"
    r"|gh[po]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|hf_[A-Za-z0-9]{16,}"
    r"|sk_live_[A-Za-z0-9]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|r8_[A-Za-z0-9]{16,}"
    r"|xai-[A-Za-z0-9]{16,}"
    r")"
)


class IngestError(RuntimeError):
    """Raised on unreadable media, missing ffmpeg/ffprobe, or invalid transcript."""


class LocalFileOnlyError(IngestError):
    """Raised when a URL or non-local path is passed to Class-0 ingestion."""


def ensure_local_file(raw: str | Path) -> Path:
    text = str(raw).strip()
    if URL_SCHEME_RE.match(text):
        raise LocalFileOnlyError(
            f"Remote URL refused in Class-0 ingest: {text!r}. Download the video locally first."
        )
    path = Path(text)
    if not path.is_file():
        raise IngestError(f"Local file not found: {path}")
    resolved = path.resolve()
    if path.suffix.lower() in PLAYLIST_EXTENSIONS or resolved.suffix.lower() in PLAYLIST_EXTENSIONS:
        raise IngestError("Playlist inputs are not allowed in local video ingest")
    return resolved


def _input_args(path: Path) -> list[str]:
    return ["-protocol_whitelist", "file", "-i", f"file:{path.resolve()}"]


def _run(cmd: list[str], *, timeout: float, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    if not math.isfinite(timeout) or timeout <= 0:
        raise IngestError(f"{cmd[0]} timeout must be finite and positive")
    try:
        proc = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, check=False, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise IngestError(f"{cmd[0]} timed out after {timeout:g}s") from exc
    except FileNotFoundError as exc:
        raise IngestError(f"{cmd[0]} is not installed") from exc
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()[-2000:]
        raise IngestError(f"{cmd[0]} failed: {err}")
    return proc


def _fmt_mmss(sec: float) -> str:
    total = max(0, int(round(sec)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _fmt_slug(sec: float) -> str:
    total = max(0, int(round(sec)))
    m, s = divmod(total, 60)
    return f"{m:02d}m{s:02d}s"


def _to_sec(h: str | None, m: str, s: str, ms: str) -> float:
    return (int(h) * 3600 if h else 0) + int(m) * 60 + int(s) + int(ms) / 1000.0


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _finite_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _video_duration(fmt: dict[str, Any], vstream: dict[str, Any]) -> float | None:
    """End of the video stream on the container clock; other streams may run longer."""
    ends = []
    container = _finite_float(fmt.get("duration"))
    if container is not None and container > 0:
        ends.append(container)
    stream = _finite_float(vstream.get("duration"))
    if stream is not None and stream > 0:
        # ffmpeg seeks relative to the container start, so count a late video start.
        lead = (_finite_float(vstream.get("start_time")) or 0.0) - (_finite_float(fmt.get("start_time")) or 0.0)
        ends.append(stream + max(0.0, lead))
    return min(ends, default=None)


def probe_video(path: str | Path, *, probe_timeout: float = PROBE_TIMEOUT) -> dict[str, Any]:
    local = ensure_local_file(path)
    proc = _run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", *_input_args(local)],
        timeout=probe_timeout,
    )
    data = json.loads(proc.stdout)
    fmt = data.get("format") or {}
    for token in (fmt.get("format_name") or "").lower().split(","):
        if token.strip() in UNSAFE_FORMATS:
            raise IngestError(f"Unsafe video format: {token.strip()}")
    streams = data.get("streams", [])
    vstream = next((s for s in streams if s.get("codec_type") == "video"), {})
    if not vstream.get("width") or not vstream.get("height"):
        raise IngestError(f"{local.name} has no readable video stream")
    for field in ("avg_frame_rate", "r_frame_rate"):
        try:
            fps = Fraction(str(vstream.get(field)))
            if fps > 0 and float(fps) > 0:
                break
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
    else:
        raise IngestError(f"{local.name} has invalid frame rate")
    duration = _video_duration(fmt, vstream)
    if duration is None:
        raise IngestError(f"{local.name} has invalid duration")
    if duration > MAX_VIDEO_DURATION:
        raise IngestError(f"{local.name} duration {duration:g}s exceeds the {MAX_VIDEO_DURATION:g}s limit")
    sub_streams = [
        {"index": s.get("index"), "codec": s.get("codec_name"), "language": (s.get("tags") or {}).get("language")}
        for s in streams
        if s.get("codec_type") == "subtitle"
    ]
    return {
        "file": local.name,
        "duration": round(duration, 3),
        "width": int(vstream["width"]),
        "height": int(vstream["height"]),
        "fps": float(fps),
        "fps_fraction": f"{fps.numerator}/{fps.denominator}",
        "audio": any(s.get("codec_type") == "audio" for s in streams),
        "subtitles": sub_streams,
    }


def _rolled_words(prev: list[str], cur: list[str]) -> int:
    """Count the leading words of `cur` that only redraw the end of the previous cue's lines."""
    for n in range(min(len(prev), len(cur)), 0, -1):
        if prev[-n:] == cur[:n]:
            return sum(len(line.split()) for line in cur[:n])
    old, new = " ".join(prev).split(), " ".join(cur).split()
    # One shared word is not evidence of a redraw: "add a blend" / "blend the masks".
    return next((n for n in range(min(len(old), len(new)), 1, -1) if old[-n:] == new[:n]), 0)


def _collapse_rolling_cues(entries: list[dict[str, Any]], lines: list[list[str]]) -> list[dict[str, Any]]:
    """Keep only the new words of each cue when the captions roll; otherwise return `entries` unchanged."""
    rolled = [0] * len(entries)
    adjacent = 0
    for i in range(1, len(entries)):
        if abs(entries[i]["start"] - entries[i - 1]["end"]) <= ROLLING_CUE_GAP:
            adjacent += 1
            rolled[i] = _rolled_words(lines[i - 1], lines[i])
    # Ordinary subtitles repeat a phrase now and then; rolling captions do it on nearly every cue.
    # A single repeat is no evidence either way, however short the transcript is.
    rolled_count = sum(n > 0 for n in rolled)
    if rolled_count < 2 or 3 * rolled_count < max(1, adjacent):
        return entries
    fresh = ({**cue, "text": " ".join(cue["text"].split()[n:])} for cue, n in zip(entries, rolled))
    return [cue for cue in fresh if cue["text"]]


def parse_transcript_text(text: str, ext: str = ".vtt") -> list[dict[str, Any]]:
    """Normalize VTT, SRT, or plain TXT transcripts into [{'start', 'end', 'text'}].

    Rolling captions (YouTube auto-subtitles) are reduced to the words each cue adds.
    """
    low = ext.lower()
    if low == ".txt":
        entries: list[dict[str, Any]] = []
        for idx, line in enumerate(text.splitlines()):
            clean = line.strip()
            if clean:
                entries.append({"start": float(idx), "end": float(idx), "text": clean})
        return entries

    entries = []
    entry_lines: list[list[str]] = []
    cur_start: float | None = None
    cur_end: float | None = None
    buf: list[str] = []
    in_note = False

    def flush() -> None:
        nonlocal cur_start, cur_end, buf
        if cur_start is not None and buf:
            lines = [" ".join(line.split()) for line in TAG_RE.sub("", "\n".join(buf)).split("\n")]
            lines = [line for line in lines if line]
            joined = " ".join(lines)
            cue = {"start": round(cur_start, 3), "end": round(cur_end or cur_start, 3), "text": joined}
            if joined and (not entries or entries[-1] != cue):
                entries.append(cue)
                entry_lines.append(lines)
        cur_start = None
        cur_end = None
        buf = []

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            # YouTube draws an empty first caption row as a lone space; only an empty line ends a VTT cue.
            if line and low == ".vtt" and cur_start is not None and not buf:
                continue
            flush()
            in_note = False
            continue
        if in_note:
            continue
        if low == ".vtt" and cur_start is None and (stripped == "NOTE" or stripped.startswith(("NOTE ", "NOTE\t"))):
            in_note = True
            continue
        m = TIMESTAMP_VTT_RE.match(stripped)
        if m:
            flush()
            cur_start = _to_sec(m.group(1), m.group(2), m.group(3), m.group(4))
            cur_end = _to_sec(m.group(5), m.group(6), m.group(7), m.group(8))
            continue
        if cur_start is not None:
            buf.append(stripped)
    flush()
    return _collapse_rolling_cues(entries, entry_lines)


def _find_sibling_transcript(video: Path) -> Path | None:
    stem = video.stem
    parent = video.parent
    for suffix in (".en.vtt", ".vtt", ".en.srt", ".srt", ".txt"):
        cand = parent / f"{stem}{suffix}"
        if cand.is_file():
            return cand
    return None


def _extract_embedded_subtitle(
    video: Path, sub_info: dict[str, Any], out_vtt: Path, *, ffmpeg_timeout: float = FFMPEG_TIMEOUT
) -> bool:
    proc = _run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *_input_args(video), "-map", f"0:{sub_info['index']}", str(out_vtt)],
        timeout=ffmpeg_timeout,
        check=False,  # Embedded subtitles are optional and may use an unsupported codec.
    )
    return proc.returncode == 0 and out_vtt.is_file() and out_vtt.stat().st_size > 0


def _sampler(every: float, fps: Fraction, lead: float = 0.0) -> str:
    step = Fraction(str(every))
    return (
        f"settb=AVTB,setpts=PTS-{lead + 0.25 / float(fps):.6f}/TB,"
        f"fps=fps={step.denominator}/{step.numerator}:round=up:start_time=0"
    )


def _check_overview_tiles(duration: float, every: float) -> None:
    # A subnormal interval overflows the quotient to infinity.
    tiles = duration / every
    if not math.isfinite(tiles) or tiles > MAX_OVERVIEW_TILES:
        raise IngestError(f"--every {every:g} needs more than {MAX_OVERVIEW_TILES} overview tiles; use a larger interval")


def _overview_pages(sheet_name: str, tiles: int) -> list[str]:
    """Name the readable pages for `tiles` tiles; a sheet that fits on one page is its own page."""
    if tiles <= OVERVIEW_PAGE_TILES:
        return [sheet_name]
    return [f"overview_page_{n:02d}.png" for n in range(1, -(-tiles // OVERVIEW_PAGE_TILES) + 1)]


def _label_height(tile_width: int) -> int:
    return max(22, tile_width // 30)


def _guard_output_image(path: Path, video: Path) -> None:
    if path.is_symlink():
        raise IngestError(f"Refusing symlinked output path: {path}")
    if path.exists() and path.samefile(video):
        raise IngestError("Output image would overwrite the input video")


@contextmanager
def _open_image(path: Path) -> Iterator[Any]:
    from PIL import Image

    try:
        with Image.open(path) as im:
            yield im
    except Image.DecompressionBombError as exc:
        raise IngestError(str(exc)) from exc


def _save_grid(shots: list[Path], labels: list[str], cols: int, tile: tuple[int, int], out_png: Path) -> None:
    """Paste the shots into a grid, each below its label; shots larger than `tile` are scaled down."""
    from PIL import Image, ImageDraw, ImageFont

    tile_w, tile_h = tile
    label_h = _label_height(tile_w)
    rows = -(-len(shots) // cols)
    sheet = Image.new("RGB", (min(cols, len(shots)) * tile_w, rows * (tile_h + label_h)), (14, 16, 20))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(round(label_h * 0.64))
    for idx, (label, shot) in enumerate(zip(labels, shots)):
        cx = (idx % cols) * tile_w
        cy = (idx // cols) * (tile_h + label_h)
        with _open_image(shot) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail(tile, Image.Resampling.LANCZOS)
            sheet.paste(rgb, (cx, cy + label_h))
        draw.text((cx + 6, cy + label_h // 2), label, fill=(215, 245, 110), font=font, anchor="lm")
    sheet.save(out_png)


def _render_overview_sheet(
    video: Path,
    info: dict[str, Any],
    out_png: Path,
    *,
    every: float = 10.0,
    cols: int = 4,
    tile_width: int = 360,
    ffmpeg_timeout: float = FFMPEG_TIMEOUT,
) -> list[float]:
    """Save the overview sheet, plus `_overview_pages` beside it when it has too many tiles to read."""
    fps = Fraction(info["fps_fraction"])
    duration = float(info["duration"])
    if duration <= every:
        every = max(1.0, round(duration / 4.0, 2))
    _check_overview_tiles(duration, every)
    wanted = [k * every for k in range(math.ceil(duration / every - 1e-6))]
    wanted = [t for t in wanted if t < duration - 0.5 / float(fps)]
    if not wanted:
        wanted = [0.0]

    def tile_size(width: int) -> tuple[int, int]:
        return width, max(2, round(width * info["height"] / info["width"] / 2) * 2)

    paged = len(wanted) > OVERVIEW_PAGE_TILES
    shot_w, shot_h = tile_size(max(tile_width, OVERVIEW_PAGE_TILE_WIDTH) if paged else tile_width)
    with tempfile.TemporaryDirectory(prefix="mm_overview_") as tmp:
        _run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                *_input_args(video),
                "-an",
                "-vf",
                f"{_sampler(every, fps)},scale={shot_w}:{shot_h}",
                "-frames:v",
                str(len(wanted)),
                "-fps_mode",
                "passthrough",
                str(Path(tmp) / "%06d.png"),
            ],
            timeout=ffmpeg_timeout,
        )
        shots = sorted(Path(tmp).glob("*.png"))
        if not shots:
            raise IngestError("Failed to decode overview frames from video")
        times = wanted[: len(shots)]
        labels = [_fmt_mmss(t) for t in times]
        pages = _overview_pages(out_png.name, len(shots))
        for name in (out_png.name, *pages):
            _guard_output_image(out_png.with_name(name), video)
        _save_grid(shots, labels, cols, tile_size(tile_width), out_png)
        if len(shots) > OVERVIEW_PAGE_TILES:
            for page, name in enumerate(pages):
                part = slice(page * OVERVIEW_PAGE_TILES, (page + 1) * OVERVIEW_PAGE_TILES)
                _save_grid(shots[part], labels[part], OVERVIEW_PAGE_COLS, (shot_w, shot_h), out_png.with_name(name))
    return [round(t, 3) for t in times]


def _spread(items: list[float], count: int) -> list[float]:
    """Pick at most `count` items at even index steps, always keeping the first and (if count > 1) the last."""
    if len(items) <= count:
        return items
    step = (len(items) - 1) / max(1, count - 1)
    return [items[round(i * step)] for i in range(count)]


def _detect_scene_timestamps(
    video: Path,
    threshold: float,
    min_gap: float,
    max_frames: int | None = None,
    *,
    ffmpeg_timeout: float = FFMPEG_TIMEOUT,
) -> list[float]:
    """Return the cuts at least `min_gap` apart over the whole video, spread down to `max_frames` if given."""
    proc = _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "info",
            *_input_args(video),
            "-an",
            "-vf",
            f"select='gt(scene,{threshold})',showinfo",
            "-f",
            "null",
            "-",
        ],
        timeout=ffmpeg_timeout,
    )
    err = proc.stderr.decode("utf-8", errors="replace")
    raw_times = [0.0] + [float(m.group(1)) for m in SHOWINFO_PTS_RE.finditer(err)]
    picked: list[float] = []
    for ts in raw_times:
        if not picked or (ts - picked[-1] >= min_gap):
            picked.append(round(ts, 3))
    return picked if max_frames is None else _spread(picked, max_frames)


def _validate_sampling(every: float, max_frames: int, limit: int = MAX_KEYFRAMES) -> None:
    if not math.isfinite(every) or every <= 0:
        raise IngestError("--every must be finite and positive")
    if type(max_frames) is not int or max_frames < 1:
        raise IngestError("--max-frames must be an integer >= 1")
    if max_frames > limit:
        raise IngestError(f"--max-frames must be <= {limit}")


def _validate_width(width: int) -> None:
    if type(width) is not int or width < 64:
        raise IngestError("--width must be an integer >= 64")


def extract_frame(
    video_path: str | Path,
    at_sec: float,
    out_png: str | Path,
    *,
    width: int | None = None,
    probe_timeout: float = PROBE_TIMEOUT,
    ffmpeg_timeout: float = FFMPEG_TIMEOUT,
) -> dict[str, Any]:
    """Extract a single frame at `at_sec` (native resolution unless `width` is set)."""
    video = ensure_local_file(video_path)
    if not math.isfinite(at_sec) or at_sec < 0:
        raise IngestError("--at must be finite and non-negative")
    if width is not None:
        _validate_width(width)
    info = probe_video(video, probe_timeout=probe_timeout)
    return _extract_frame(video, info, at_sec, out_png, width=width, ffmpeg_timeout=ffmpeg_timeout)


def _extract_frame(
    video: Path, info: dict[str, Any], at_sec: float, out_png: str | Path, *, width: int | None, ffmpeg_timeout: float
) -> dict[str, Any]:
    """Decode a frame using the already inspected input, including in multi-frame jobs."""
    last = max(0.0, info["duration"] - max(1.0 / info["fps"], 0.05))
    # Round down: seeking even 1 ms past the last frame's timestamp decodes nothing.
    ts = min(float(at_sec), math.floor(last * 1000) / 1000)
    dest = Path(out_png).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if dest.samefile(video):
            raise IngestError("Output frame would overwrite the input video")
        dest.unlink()  # A stale file must not pass for a decoded frame.
    scale = [f"scale='min({int(width)},iw)':-2"] if width else []

    def decode(start: float, loglevel: str, filters: list[str], *output: str, check: bool) -> str | None:
        """Return ffmpeg's log if it wrote a frame, else None."""
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", loglevel, "-y", "-ss", f"{start:.3f}", *_input_args(video), "-an"]
        if filters:
            cmd += ["-vf", ",".join(filters)]
        proc = _run([*cmd, *output, str(dest)], timeout=ffmpeg_timeout, check=check)
        if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
            return None
        return proc.stderr.decode("utf-8", errors="replace")

    if decode(ts, "error", scale, "-frames:v", "1", check=False) is None:
        # Nothing decodes from ts on (VFR or inaccurate duration): step back and keep the last frame.
        back = 1.0
        while True:
            start = round(max(0.0, ts - back), 3)
            log = decode(start, "info", ["showinfo", *scale], "-update", "1", check=True)
            if log is not None:
                break
            if start == 0:
                raise IngestError(f"Failed to extract frame at {ts:.2f}s")
            back *= 4
        shown = SHOWINFO_PTS_RE.findall(log)
        ts = start + float(shown[-1]) if shown else start
    return {"file": str(dest), "time": round(ts, 3), "label": _fmt_mmss(ts)}


def extract_window_report(
    video_path: str | Path,
    start_sec: float,
    end_sec: float,
    every: float,
    out_dir: str | Path,
    *,
    width: int | None = None,
    max_frames: int = 24,
    probe_timeout: float = PROBE_TIMEOUT,
    ffmpeg_timeout: float = FFMPEG_TIMEOUT,
) -> dict[str, Any]:
    """Extract frames every `every` seconds in [start_sec, end_sec) and report whether `max_frames` cut them short.

    `requested_count` covers only the part of the window inside the video.
    """
    video = ensure_local_file(video_path)
    _validate_sampling(every, max_frames, MAX_WINDOW_FRAMES)
    if every < MIN_WINDOW_INTERVAL:
        raise IngestError(f"--every must be >= {MIN_WINDOW_INTERVAL:g} seconds for a window")
    if width is not None:
        _validate_width(width)
    if not math.isfinite(start_sec) or not math.isfinite(end_sec) or not 0 <= start_sec < end_sec:
        raise IngestError("Window requires finite times with 0 <= start < end")
    info = probe_video(video, probe_timeout=probe_timeout)
    stop = min(float(end_sec), info["duration"])
    steps = (stop - start_sec) / every
    if not math.isfinite(steps):
        raise IngestError("Window times are out of range for --every")
    # The tolerance keeps float error from adding a frame at the end of the window.
    requested = max(1, math.ceil(steps - 1e-6)) if steps > 0 else 0
    dest = Path(out_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    frames: list[dict[str, Any]] = []
    for idx in range(min(requested, max_frames)):
        ts = start_sec + idx * every
        fp = dest / f"win_{idx + 1:03d}_{_fmt_slug(ts)}.png"
        frames.append(_extract_frame(video, info, ts, fp, width=width, ffmpeg_timeout=ffmpeg_timeout))
    return {
        "frames": frames,
        "requested_count": requested,
        "extracted_count": len(frames),
        "truncated": requested > len(frames),
        "max_frames": max_frames,
        "last_time": frames[-1]["time"] if frames else None,
    }


def extract_window(
    video_path: str | Path,
    start_sec: float,
    end_sec: float,
    every: float,
    out_dir: str | Path,
    *,
    width: int | None = None,
    max_frames: int = 24,
    probe_timeout: float = PROBE_TIMEOUT,
    ffmpeg_timeout: float = FFMPEG_TIMEOUT,
) -> list[dict[str, Any]]:
    """Return only the frames of `extract_window_report`."""
    return extract_window_report(
        video_path, start_sec, end_sec, every, out_dir,
        width=width, max_frames=max_frames, probe_timeout=probe_timeout, ffmpeg_timeout=ffmpeg_timeout,
    )["frames"]


def _crop_png(path: Path, crop: tuple[int, int, int, int], width: int | None) -> None:
    """Crop a decoded frame in place, then scale it down to `width`."""
    from PIL import Image

    x, y, w, h = crop
    with _open_image(path) as im:
        frame_w, frame_h = im.size
        inside = x + w <= frame_w and y + h <= frame_h
        part = im.crop((x, y, x + w, y + h)) if inside else None
    if part is None:
        path.unlink()  # Do not leave an uncropped frame behind.
        raise IngestError(f"--crop {x},{y},{w},{h} exceeds the {frame_w}x{frame_h} frame")
    if width is not None and width < w:
        part = part.resize((width, max(1, round(h * width / w))), Image.Resampling.LANCZOS)
    part.save(path)


def extract_frames(
    video_path: str | Path,
    times: list[float],
    out_dir: str | Path,
    *,
    width: int | None = None,
    crop: tuple[int, int, int, int] | None = None,
    montage: bool = False,
    cols: int = 2,
    probe_timeout: float = PROBE_TIMEOUT,
    ffmpeg_timeout: float = FFMPEG_TIMEOUT,
) -> dict[str, Any]:
    """Extract one frame per time, optionally cropped to (x, y, w, h) source pixels, plus a labeled montage.png."""
    video = ensure_local_file(video_path)
    if not 1 <= len(times) <= MAX_WINDOW_FRAMES:
        raise IngestError(f"--at needs between 1 and {MAX_WINDOW_FRAMES} times")
    if any((number := _finite_float(at)) is None or number < 0 for at in times):
        raise IngestError("--at must be finite and non-negative")
    if width is not None:
        _validate_width(width)
    if crop is not None and (
        len(crop) != 4 or any(type(v) is not int for v in crop) or min(crop) < 0 or min(crop[2:]) < 1
    ):
        raise IngestError("--crop must be integers x,y,w,h with x, y >= 0 and w, h >= 1")
    if type(cols) is not int or cols < 1:
        raise IngestError("--cols must be an integer >= 1")
    info = probe_video(video, probe_timeout=probe_timeout)
    if montage:
        tile_w, tile_h = crop[2:] if crop else (info["width"], info["height"])
        if width is not None and width < tile_w:
            tile_w, tile_h = width, math.ceil(tile_h * width / tile_w)
        rows = -(-len(times) // cols)
        if min(cols, len(times)) * tile_w * rows * (tile_h + _label_height(tile_w)) > MAX_MONTAGE_PIXELS:
            raise IngestError("Montage is too large; use fewer --at times, a --crop, or a smaller --width")
    dest = Path(out_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    montage_path = dest / "montage.png" if montage else None
    if montage_path is not None:
        _guard_output_image(montage_path, video)
    frames: list[dict[str, Any]] = []
    for idx, at in enumerate(map(float, times), start=1):
        fp = dest / f"frame_{idx:03d}_{_fmt_slug(at)}.png"
        # Crop coordinates are source pixels, so scale only after cropping.
        frames.append(
            _extract_frame(video, info, at, fp, width=None if crop else width, ffmpeg_timeout=ffmpeg_timeout)
        )
        if crop:
            _crop_png(fp, crop, width)
    if montage_path is not None:
        with _open_image(Path(frames[0]["file"])) as im:
            tile = im.size
        labels = [f"{frame['label']} ({frame['time']:.2f}s)" for frame in frames]
        _save_grid([Path(frame["file"]) for frame in frames], labels, cols, tile, montage_path)
    return {"frames": frames, "montage": str(montage_path) if montage_path else None}


def extract_video(
    video_path: str | Path,
    out_dir: str | Path,
    *,
    transcript_path: str | Path | None = None,
    every: float = 10.0,
    scene_thresh: float = 0.12,
    min_gap: float = 4.0,
    max_frames: int = 32,
    width: int = 1280,
    probe_timeout: float = PROBE_TIMEOUT,
    ffmpeg_timeout: float = FFMPEG_TIMEOUT,
    progress: bool = False,
) -> dict[str, Any]:
    """Extract overview sheet, high-res keyframes, and normalized transcript from a local video.

    `progress` logs each stage to stderr; stdout stays free for the caller's JSON.
    """

    def log(message: str) -> None:
        if progress:
            print(f"[ingest] {message}", file=sys.stderr, flush=True)

    video = ensure_local_file(video_path)
    _validate_sampling(every, max_frames)
    _validate_width(width)
    if not math.isfinite(min_gap) or min_gap < 0:
        raise IngestError("--min-gap must be finite and non-negative")
    if not math.isfinite(scene_thresh) or not 0 <= scene_thresh <= 1:
        raise IngestError("--scene-thresh must be between 0 and 1")
    info = probe_video(video, probe_timeout=probe_timeout)
    _check_overview_tiles(info["duration"], every)
    dest = Path(out_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    kf_dir = dest / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    log(f"hashing {video.name} ({_fmt_mmss(info['duration'])})")
    source_sha = _sha256_file(video)

    # Transcript discovery: explicit -> sibling -> embedded subtitle stream.
    transcript_entries: list[dict[str, Any]] = []
    transcript_origin = "none"
    if transcript_path is not None:
        tfile = ensure_local_file(transcript_path)
        transcript_entries = parse_transcript_text(tfile.read_text(encoding="utf-8", errors="replace"), tfile.suffix)
        transcript_origin = "explicit"
    else:
        sibling = _find_sibling_transcript(video)
        if sibling is not None:
            transcript_entries = parse_transcript_text(sibling.read_text(encoding="utf-8", errors="replace"), sibling.suffix)
            transcript_origin = "sibling"
        elif info["subtitles"]:
            emb = dest / "embedded.vtt"
            if _extract_embedded_subtitle(video, info["subtitles"][0], emb, ffmpeg_timeout=ffmpeg_timeout):
                transcript_entries = parse_transcript_text(emb.read_text(encoding="utf-8", errors="replace"), ".vtt")
                transcript_origin = "embedded"

    transcript_txt_path: Path | None = None
    transcript_json_path: Path | None = None
    if transcript_entries:
        transcript_txt_path = dest / "transcript.txt"
        transcript_json_path = dest / "transcript.json"
        transcript_txt_path.write_text(
            "\n".join(f"[{_fmt_mmss(e['start'])}] {e['text']}" for e in transcript_entries) + "\n",
            encoding="utf-8",
        )
        transcript_json_path.write_text(json.dumps(transcript_entries, indent=2) + "\n", encoding="utf-8")

    log(f"transcript: {transcript_origin}, {len(transcript_entries)} entries")
    log("rendering overview")
    overview_path = dest / "overview_sheet.png"
    overview_times = _render_overview_sheet(video, info, overview_path, every=every, ffmpeg_timeout=ffmpeg_timeout)

    log("detecting scene cuts")
    cuts = _detect_scene_timestamps(video, scene_thresh, min_gap, ffmpeg_timeout=ffmpeg_timeout)
    timestamps = _spread(cuts, max_frames)
    mode = "scene_detect"
    if len(cuts) < 4:
        mode = "uniform_fallback"
        count = min(max_frames, max(4, int(math.ceil(info["duration"] / max(1.0, every)))))
        step = info["duration"] / float(count)
        timestamps = [round(i * step, 3) for i in range(count)]

    log(f"extracting {len(timestamps)} keyframes ({mode}, {len(cuts)} cuts detected)")
    keyframes: list[dict[str, Any]] = []
    for idx, ts in enumerate(timestamps, start=1):
        kf_path = kf_dir / f"kf_{idx:03d}_{_fmt_slug(ts)}.png"
        rec = _extract_frame(video, info, ts, kf_path, width=width, ffmpeg_timeout=ffmpeg_timeout)
        rec["file"] = kf_path.relative_to(dest).as_posix()
        keyframes.append(rec)
        if idx % 10 == 0 or idx == len(timestamps):
            log(f"keyframes {idx}/{len(timestamps)}")

    manifest = {
        "schema_version": 1,
        "source_file": video.name,
        "source_sha256": source_sha,
        "video": info,
        "keyframe_mode": mode,
        "overview_sheet": "overview_sheet.png",
        "overview_pages": _overview_pages(overview_path.name, len(overview_times)),
        "overview_timestamps": overview_times,
        "keyframes_total_detected": len(cuts),
        "keyframes_truncated": len(cuts) > max_frames,
        "keyframes": keyframes,
        "transcript_origin": transcript_origin,
        "transcript_entries": len(transcript_entries),
        "transcript_txt": "transcript.txt" if transcript_txt_path else None,
        "transcript_json": "transcript.json" if transcript_json_path else None,
        "next_steps": [
            "Open every overview_pages image and transcript.txt to locate graph construction and tip segments.",
            "Open relevant keyframes/kf_*.png; use `ingest frame` at native resolution for unreadable slider values.",
            "Map every node name via `materials.py catalog search/inspect` before building a .ptex graph.",
            "Run `materials.py graph validate` and `materials.py bake --target all --size 256 --qa` and inspect the QA sheets.",
            "Commit verified recipes via `materials.py recipe add` and tips via `materials.py tips add` (Project Pool by default).",
        ],
    }
    (dest / "ingest_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _privacy_kinds(text: str) -> list[str]:
    kinds = []
    for rx, kind in (
        (_UNIX_HOME_RE, "local home path"),
        (_WINDOWS_USER_RE, "Windows user path"),
        (_API_KEY_RE, "API key prefix"),
    ):
        if rx.search(text):
            kinds.append(kind)
    for match in _EMAIL_RE.finditer(text):
        if not _ASSET_SCALE_RE.match("@" + match.group(1)):
            kinds.append("email address")
            break
    return kinds


def scan_metadata_privacy(obj: Any, label: str = "metadata") -> list[str]:
    """Reject local home paths, Windows user paths, emails, or API keys in pool metadata."""
    issues: list[str] = []

    def walk(val: Any, path: str) -> None:
        if isinstance(val, str):
            for kind in _privacy_kinds(val):
                issues.append(f"{path}: contains {kind} (<redacted>)")
        elif isinstance(val, dict):
            for k, v in val.items():
                kinds = _privacy_kinds(str(k))
                for kind in kinds:
                    issues.append(f"{path}: key contains {kind} (<redacted>)")
                # Never repeat a sensitive key in a descendant's field path.
                field = "<redacted>" if kinds else k
                walk(v, f"{path}.{field}")
        elif isinstance(val, list):
            for i, item in enumerate(val):
                walk(item, f"{path}[{i}]")

    walk(obj, "<redacted>" if _privacy_kinds(label) else label)
    return issues
