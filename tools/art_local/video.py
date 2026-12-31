#!/usr/bin/env python3
"""Look at and cut gameplay footage with local ffmpeg. Class 0: files on this machine only.

    video.py probe take.mkv
    video.py contact take.mkv sheet.png --every 2        # timestamped grid: look, then pick in and out points
    video.py first-frame take.mkv                        # first bright, busy frame; fails if there is none
    video.py compile edit.json trailer.mp4 [--preview]

Edit list (only "segments" is required; paths are relative to the JSON file):
  {"size": [1920, 1080], "fps": 30, "fade_out": 0.8, "clip_volume": 0.6,
   "theme": {"accent": "#B6FF3B", "text": "#FFFFFF", "chip": "#0A0D12E0", "font": "title.ttf"},
   "transition": {"type": "fade", "duration": 0.3},
   "music": {"path": "track.ogg", "volume": 0.8, "start": 0},
   "segments": [
     {"card": {"title": "Your Game", "sub": "A lantern-lit descent", "bg": "#05070A"}, "dur": 2.2},
     {"clip": "take.mkv", "in": 12.0, "dur": 4.0, "title": "Climb the flooded shaft", "fill": "blur",
      "speed": 1.0, "volume": 0.6, "transition": {"type": "cut"}}]}
  A transition belongs to the segment it leads into: any ffmpeg xfade type, or "cut".
  "fill" is blur, crop or pad, for clips with another aspect ratio.

Adapted from universal-modder um/video.py (MIT, Copyright (c) 2026 Rehan and universal-modder contributors).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any

EDIT_KEYS = {"size", "fps", "fade_out", "clip_volume", "theme", "transition", "music", "segments"}
SEGMENT_KEYS = {"card", "clip", "in", "dur", "title", "fill", "speed", "volume", "transition"}
CARD_KEYS = {"title", "sub", "bg"}
THEME = {"accent": "#B6FF3B", "text": "#FFFFFF", "chip": "#0A0D12E0"}


class VideoError(RuntimeError):
    """Unreadable input, a bad edit list or an ffmpeg failure."""


class NoFrameFound(VideoError):
    """No frame in the search window looks like gameplay."""


# --------------------------------------------------------------------------- ffmpeg


def _input(path: str | Path) -> list[str]:
    """Input arguments that can only open a local file: no URLs, and no playlists that fetch them."""
    path = Path(path)
    if not path.is_file():
        raise VideoError(f"no such file: {path}")
    return ["-protocol_whitelist", "file", "-i", f"file:{path.resolve()}"]


def _run(cmd: list[str]) -> bytes:
    try:
        proc = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    except FileNotFoundError as exc:
        raise VideoError(f"{cmd[0]} is not installed") from exc
    if proc.returncode:
        raise VideoError(f"{cmd[0]} failed: {proc.stderr.decode(errors='replace').strip()[-2000:]}")
    return proc.stdout


def _ffmpeg(*args: Any) -> bytes:
    return _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)])


def probe(path: str | Path) -> dict[str, Any]:
    data = json.loads(_run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", *_input(path)]))
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), {})
    rate = Fraction(video.get("avg_frame_rate", "0/1").replace("/0", "/1"))
    return {
        "duration": float(data["format"].get("duration") or video.get("duration") or 0),
        "width": video.get("width"),
        "height": video.get("height"),
        "fps": rate,
        "audio": any(s["codec_type"] == "audio" for s in data["streams"]),
    }


def _video_info(path: str | Path) -> dict[str, Any]:
    info = probe(path)
    if not info["width"] or not info["fps"] or not info["duration"]:
        raise VideoError(f"{path} has no readable video stream")
    return info


def _sampler(every: float, fps: Fraction, lead: float = 0.0) -> str:
    """One frame per `every` seconds: the frame on screen at exactly k * every, after a `lead` offset.

    The default rounding picks the frame nearest to the middle of each interval, so labels drift by
    half an interval. round=up fixes that, and start_time=0 keeps tile 0 when the first frame is late.
    Shifting by a quarter frame absorbs container timestamp rounding (Matroska stores whole milliseconds).
    """
    step = Fraction(str(every))
    return (f"settb=AVTB,setpts=PTS-{lead + 0.25 / float(fps):.6f}/TB,"
            f"fps=fps={step.denominator}/{step.numerator}:round=up:start_time=0")


# --------------------------------------------------------------------------- look at footage


def contact(path: str | Path, out: str | Path, every: float = 2.0, cols: int = 6, width: int = 320,
            start: float = 0.0, end: float | None = None) -> list[float]:
    """Write a grid of timestamped frames and return the exact time of each tile."""
    from PIL import Image, ImageDraw, ImageFont

    if every <= 0 or start < 0 or cols < 1:
        raise VideoError("--every and --cols must be positive and --start not negative")
    info = _video_info(path)
    fps = info["fps"]
    begin = float(Fraction(math.floor(Fraction(str(start)) * fps + Fraction(1, 1000))) / fps)  # a real frame time
    stop = min(end if end is not None else info["duration"], info["duration"])
    # A tile past the last frame would repeat it under a false time.
    wanted = [begin + k * every for k in range(math.ceil((stop - begin) / every - 1e-6))] if stop > begin else []
    wanted = [t for t in wanted if t < info["duration"] - 0.5 / float(fps)]
    if not wanted:
        raise VideoError(f"nothing between {start} and {stop} s; the video is {info['duration']:.2f} s long")
    height = max(2, round(width * info["height"] / info["width"] / 2) * 2)
    label = 22
    with tempfile.TemporaryDirectory(prefix="art_local_") as tmp:
        # Seek half a frame early so rounding can never skip the frame at `begin`.
        seek = max(0.0, begin - 0.5 / float(fps))
        _ffmpeg("-ss", f"{seek:.6f}", *_input(path), "-an", "-vf",
                f"{_sampler(every, fps, begin - seek)},scale={width}:{height}",
                "-frames:v", len(wanted), "-fps_mode", "passthrough", Path(tmp) / "%06d.png")
        shots = sorted(Path(tmp).glob("*.png"))
        if len(shots) != len(wanted):
            raise VideoError(f"expected {len(wanted)} frames, decoded {len(shots)}")
        sheet = Image.new("RGB", (min(cols, len(shots)) * width, -(-len(shots) // cols) * (height + label)), (12, 14, 18))
        draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(14)
        for i, (t, shot) in enumerate(zip(wanted, shots)):
            x, y = (i % cols) * width, (i // cols) * (height + label)
            with Image.open(shot) as im:
                sheet.paste(im.convert("RGB"), (x, y + label))
            draw.text((x + 6, y + 3), f"{t:.2f}s", fill=(182, 255, 59), font=font)
        sheet.save(out)
    return wanted


def first_frame(path: str | Path, start: float = 0.0, step: float = 0.5, limit: float = 90,
                min_mean: float = 45, min_std: float = 18) -> float:
    """Seconds to the first bright, busy frame. Loading screens are dark or flat; gameplay is neither."""
    import numpy as np

    info = _video_info(path)
    raw = _ffmpeg("-ss", start, *_input(path), "-t", limit, "-an",
                  "-vf", f"{_sampler(step, info['fps'])},scale=160:90,format=gray", "-f", "rawvideo", "-")
    frames = np.frombuffer(raw, np.uint8).reshape(-1, 90, 160)[:, 5:-5, 20:140].astype(float)
    for k, frame in enumerate(frames):
        t = start + k * step
        if t < info["duration"] and frame.mean() > min_mean and frame.std() > min_std:
            return round(t, 3)
    raise NoFrameFound(f"no bright, busy frame in the {len(frames)} sampled from {start:g} s in {path}")


# --------------------------------------------------------------------------- titles and cards


def _rgba(text: str) -> tuple[int, ...]:
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", text):
        raise VideoError(f"bad colour {text!r}: use #RRGGBB or #RRGGBBAA")
    return tuple(bytes.fromhex(text[1:])) + ((255,) if len(text) == 7 else ())


def _font(theme: dict[str, str], size: float) -> Any:
    from PIL import ImageFont

    size = max(8, round(size))
    return ImageFont.truetype(theme["font"], size) if theme.get("font") else ImageFont.load_default(size)


def _title(text: str, w: int, h: int, theme: dict[str, str], out: Path) -> None:
    """One line, lower left, on a dark chip with an accent bar."""
    from PIL import Image, ImageDraw

    s = h / 1080
    font = _font(theme, 50 * s)
    img = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(img)
    left, bar, pad, tall = round(64 * s), round(10 * s), round(28 * s), round(84 * s)
    top = h - round(70 * s) - tall
    right = left + bar + pad * 2 + draw.textlength(text, font=font)
    if right > w:
        raise VideoError(f"title does not fit on one line: {text!r}")
    draw.rectangle((left, top, right, top + tall), fill=_rgba(theme["chip"]))
    draw.rectangle((left, top, left + bar, top + tall), fill=_rgba(theme["accent"]))
    draw.text((left + bar + pad, top + tall / 2), text, font=font, anchor="lm", fill=_rgba(theme["text"]))
    img.save(out)


def _card(card: dict[str, str], w: int, h: int, theme: dict[str, str], out: Path) -> None:
    from PIL import Image, ImageDraw

    s = h / 1080
    img = Image.new("RGB", (w, h), _rgba(card.get("bg", "#05070A"))[:3])
    draw = ImageDraw.Draw(img)
    middle = h / 2 - (40 * s if card.get("sub") else 0)
    draw.text((w / 2, middle), card.get("title", ""), font=_font(theme, 104 * s), anchor="mm", fill=_rgba(theme["text"]))
    draw.text((w / 2, middle + 110 * s), card.get("sub", ""), font=_font(theme, 44 * s), anchor="mm", fill=_rgba(theme["accent"]))
    img.save(out)


# --------------------------------------------------------------------------- compile


def _keys(what: str, data: Any, allowed: set[str]) -> None:
    if not isinstance(data, dict):
        raise VideoError(f"{what} must be a JSON object")
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise VideoError(f"{what} has unknown keys {unknown}; allowed: {sorted(allowed)}")


def _fill(mode: str, w: int, h: int) -> str:
    if mode == "crop":
        return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}"
    fit = f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos"
    if mode == "pad":
        return f"{fit},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black"
    if mode == "blur":
        small = f"{w // 4}:{h // 4}"
        return (f"split[fa][fb];[fa]scale={small}:force_original_aspect_ratio=increase,crop={small},gblur=sigma=12,"
                f"eq=brightness=-0.12,scale={w}:{h}[bg];[fb]{fit}[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
    raise VideoError(f"fill {mode!r} is not blur, crop or pad")


def _tempo(speed: float) -> str:
    """atempo takes 0.5 to 2 per filter, so chain it."""
    chain = []
    while not 0.5 <= speed <= 2:
        factor = 2.0 if speed > 2 else 0.5
        chain.append(f"atempo={factor}")
        speed /= factor
    return ",".join([*chain, f"atempo={speed:.6f}"])


def _segment(seg: dict[str, Any], edit: dict[str, Any], base: Path, theme: dict[str, str], work: Path, i: int,
             w: int, h: int, fps: int, lead_in: float) -> Path:
    dur = float(seg["dur"])
    out = work / f"seg_{i:03d}.mkv"
    codec = ["-t", f"{dur:.4f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", fps,
             "-c:a", "pcm_s16le", "-ar", 48000, "-ac", 2]
    silence = ["-f", "lavfi", "-t", f"{dur:.4f}", "-i", "anullsrc=r=48000:cl=stereo"]
    if "card" in seg:
        png = work / f"card_{i:03d}.png"
        _card(seg["card"], w, h, theme, png)
        _ffmpeg("-loop", 1, "-framerate", fps, *_input(png), *silence, "-map", "0:v", "-map", "1:a", *codec, out)
        return out

    clip = base / seg["clip"]
    info, speed, start = _video_info(clip), float(seg.get("speed", 1)), float(seg.get("in", 0))
    if speed <= 0 or start < 0:
        raise VideoError(f"segment {i}: speed must be positive and in not negative")
    if start + dur * speed > info["duration"] + 0.05:
        raise VideoError(f"segment {i}: {clip.name} is {info['duration']:.2f} s; {start} + {dur * speed:.2f} s runs past the end")
    inputs = ["-ss", f"{start:.4f}", "-t", f"{dur * speed + 0.1:.4f}", *_input(clip)]
    graph = [f"[0:v]setpts=(PTS-STARTPTS)/{speed},fps={fps},{_fill(seg.get('fill', 'blur'), w, h)},setsar=1[base]"]
    last, count = "base", 1
    if seg.get("title"):
        png = work / f"title_{i:03d}.png"
        _title(seg["title"], w, h, theme, png)
        inputs += ["-loop", 1, "-framerate", fps, "-t", f"{dur:.4f}", *_input(png)]
        graph.append(f"[1:v]format=rgba,fade=t=in:st={lead_in + 0.2:.3f}:d=0.25:alpha=1[title];[base][title]overlay=0:0[titled]")
        last, count = "titled", 2
    volume = float(seg.get("volume", edit.get("clip_volume", 0.6)))
    if info["audio"]:
        graph.append(f"[0:a]asetpts=PTS-STARTPTS,{_tempo(speed)},aresample=48000,aformat=channel_layouts=stereo,volume={volume},apad[a]")
        audio = "[a]"
    else:
        inputs += silence
        audio = f"{count}:a"
    _ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", audio, *codec, out)
    return out


def compile_edit(edit_path: str | Path, out: str | Path, preview: bool = False) -> dict[str, Any]:
    """Render an edit list to H.264/AAC and return its size, frame rate and duration."""
    edit_path, out = Path(edit_path), Path(out)
    if out.exists():
        raise VideoError(f"{out} already exists; not overwriting it")
    try:
        edit = json.loads(edit_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VideoError(f"cannot read edit list {edit_path}: {exc}") from exc
    base = edit_path.resolve().parent
    _keys("edit list", edit, EDIT_KEYS)
    segments = edit.get("segments") or []
    if not segments:
        raise VideoError("the edit list has no segments")
    default = {"type": "fade", "duration": 0.3} | edit.get("transition", {})
    theme = THEME | edit.get("theme", {})
    _keys("theme", theme, {*THEME, "font"})
    if theme.get("font"):
        theme["font"] = str(base / theme["font"])
    music = edit.get("music")
    if music is not None:
        _keys("music", music, {"path", "volume", "start"})
    w, h = edit.get("size", (1920, 1080))
    fps = int(edit.get("fps", 30))
    if w % 2 or h % 2:
        raise VideoError(f"size {w}x{h}: H.264 needs even width and height")
    if preview:
        w, h = w // 4 * 2, h // 4 * 2

    joins = []  # how each segment after the first is entered
    for i, seg in enumerate(segments):
        _keys(f"segment {i}", seg, SEGMENT_KEYS)
        if ("card" in seg) == ("clip" in seg):
            raise VideoError(f"segment {i} needs either a card or a clip")
        if "card" in seg:
            _keys(f"segment {i} card", seg["card"], CARD_KEYS)
        if float(seg.get("dur", 0)) <= 0:
            raise VideoError(f"segment {i} needs a positive dur")
        if i:
            join = default | seg.get("transition", {})
            _keys(f"segment {i} transition", join, {"type", "duration"})
            length = 0.0 if join["type"] == "cut" or join["duration"] < 1.5 / fps else float(join["duration"])
            if length >= min(float(seg["dur"]), float(segments[i - 1]["dur"])):
                raise VideoError(f"segment {i}: a {length} s transition is longer than a segment it joins")
            joins.append((join["type"], length))

    with tempfile.TemporaryDirectory(prefix="art_local_") as tmp:
        work = Path(tmp)
        files = [
            _segment(seg, edit, base, theme, work, i, w, h, fps, joins[i - 1][1] if i else 0.0) for i, seg in enumerate(segments)
        ]
        inputs = [arg for f in files for arg in _input(f)]
        # xfade needs one timebase and a declared frame rate on both sides.
        graph = [f"[{k}:v]setpts=PTS-STARTPTS,fps={fps},settb=AVTB[s{k}]" for k in range(len(files))]
        video, audio, total = "s0", "0:a", float(segments[0]["dur"])
        for k, (kind, length) in enumerate(joins, start=1):
            if length:
                graph.append(f"[{video}][s{k}]xfade=transition={kind}:duration={length}:offset={total - length:.4f}[xv{k}]")
                graph.append(f"[{audio}][{k}:a]acrossfade=d={length}:c1=tri:c2=tri[xa{k}]")
            else:
                graph.append(f"[{video}][s{k}]concat=n=2:v=1:a=0[xv{k}]")
                graph.append(f"[{audio}][{k}:a]concat=n=2:v=0:a=1[xa{k}]")
            video, audio, total = f"xv{k}", f"xa{k}", total + float(segments[k]["dur"]) - length
        fade = min(float(edit.get("fade_out", 0.8)), total)
        if fade > 0:
            graph.append(f"[{video}]fade=t=out:st={total - fade:.4f}:d={fade}[vfade];[{audio}]anull[premix]")
            video, audio = "vfade", "premix"
        if music:
            inputs += ["-ss", music.get("start", 0), *_input(base / music["path"])]
            graph.append(f"[{len(files)}:a]aresample=48000,aformat=channel_layouts=stereo,volume={music.get('volume', 0.8)}[music]")
            graph.append(f"[{audio}][music]amix=inputs=2:duration=first:normalize=0[mixed]")
            audio = "mixed"
        ending = f"afade=t=out:st={total - fade:.4f}:d={fade}," if fade > 0 else ""
        graph.append(f"[{video}]format=yuv420p[vout];[{audio}]{ending}alimiter=limit=0.95[aout]")
        out.parent.mkdir(parents=True, exist_ok=True)
        built = work / "out.mp4"
        _ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.4f}",
                "-c:v", "libx264", "-preset", "veryfast" if preview else "slow", "-crf", 23 if preview else 18,
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", built)
        try:
            with out.open("xb") as fh:
                fh.write(built.read_bytes())
        except FileExistsError as exc:
            raise VideoError(f"{out} appeared during the render; not overwriting it") from exc
    return {"file": str(out), "size": [w, h], "fps": fps, "duration": round(total, 3)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe", help="duration, size, frame rate, audio").add_argument("input")
    sub = commands.add_parser("contact", help="timestamped frame grid")
    sub.add_argument("input")
    sub.add_argument("output")
    sub.add_argument("--every", type=float, default=2.0, help="seconds between tiles")
    sub.add_argument("--cols", type=int, default=6)
    sub.add_argument("--width", type=int, default=320, help="tile width in pixels")
    sub.add_argument("--start", type=float, default=0.0)
    sub.add_argument("--end", type=float)
    sub = commands.add_parser("first-frame", help="seconds to the first gameplay frame")
    sub.add_argument("input")
    sub.add_argument("--start", type=float, default=0.0)
    sub.add_argument("--limit", type=float, default=90, help="seconds to search")
    sub = commands.add_parser("compile", help="render an edit list")
    sub.add_argument("edit")
    sub.add_argument("output")
    sub.add_argument("--preview", action="store_true", help="half size, fast encode")
    args = parser.parse_args(argv)
    try:
        if args.command == "probe":
            print(json.dumps(probe(args.input), indent=2, default=float))
        elif args.command == "contact":
            times = contact(args.input, args.output, args.every, args.cols, args.width, args.start, args.end)
            print(f"{args.output}: {len(times)} frames, {times[0]:.2f}-{times[-1]:.2f} s")
        elif args.command == "first-frame":
            print(first_frame(args.input, args.start, limit=args.limit))
        else:
            print(json.dumps(compile_edit(args.edit, args.output, args.preview)))
    except VideoError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
