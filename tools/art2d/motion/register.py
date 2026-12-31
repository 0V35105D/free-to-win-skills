"""Registration by construction: one transform, fixed when the reference is made, maps every frame back.

``prepare`` puts a master still on a clip canvas and records where. Whatever later animates that canvas,
``apply`` inverts the recorded transform with the same scale and offset for every frame, so pose, height
and contact changes survive. Nothing is fitted to a bounding box.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import numpy as np

from ..core.colour import parse_hex
from ..core.io import (InputError, decode_rgba, frame_files, json_text, pinned_bytes, png_bytes, read_bytes,
                       read_json, sha256_bytes)
from ..core.publish import check
from ..core.regions import bbox
from ..core.resample import place
from ..core.schema import validate

SOLID = 128
JUMP_SHARE = 0.10  # a foot line that moves this share of the body height is a jump, not jitter


def prepare(master: np.ndarray, name: str, anchor: Sequence[float], canvas: Sequence[int], *, key: str = "#ff00ff",
            sampling: str = "linear", margin: float = 0.1) -> dict[str, bytes | str]:
    """Files master.png, master.json, reference.png (the master on its key canvas) and job.json."""
    height, width = master.shape[:2]
    scale = min(canvas[0] / width, canvas[1] / height) * (1 - 2 * margin)
    if sampling == "nearest":
        scale = float(int(scale))
        if scale < 1:
            raise InputError("the canvas is too small for a pixel master at a whole scale")
    offset = [float(round((canvas[0] - width * scale) / 2)), float(round((canvas[1] - height * scale) / 2))]
    image = png_bytes(master)
    record = {"schema": "art2d.master.v1", "name": name, "image": {"path": "master.png", "sha256": sha256_bytes(image)},
              "size": [width, height], "anchor": list(anchor), "sampling": sampling}
    record_text = json_text(validate(record, "master.v1"))
    placed = place(master, scale, tuple(offset), tuple(canvas), "nearest" if sampling == "nearest" else "lanczos")
    alpha = placed[..., 3:] / 255.0
    ground = placed[..., :3] * alpha + np.array(parse_hex(key)) * (1 - alpha)
    reference = png_bytes(np.dstack([np.round(ground).astype(np.uint8), np.full(alpha.shape[:2], 255, np.uint8)]))
    job = {"schema": "art2d.job.v1", "name": name, "key": key,
           "master": {"path": "master.json", "sha256": sha256_bytes(record_text.encode())},
           "reference": {"path": "reference.png", "sha256": sha256_bytes(reference), "size": list(canvas),
                         "scale": scale, "offset": offset}}
    return {"master.png": image, "master.json": record_text, "reference.png": reference,
            "job.json": json_text(validate(job, "job.v1"))}


def _foot_and_x(alpha: np.ndarray) -> tuple[int, float, int] | None:
    """(foot line, centre of mass x, height) of the solid figure."""
    solid = alpha >= SOLID
    box = bbox(solid)
    if box is None:
        return None
    return box[3], float(np.nonzero(solid)[1].mean()), box[3] - box[1]


def register(job_path: str | Path, frames_dir: str | Path, *, lock: Sequence[str] = (),
             pad: Sequence[int] = (0, 0, 0, 0)) -> tuple[dict[str, bytes | str], list[dict[str, Any]], dict[str, Any]]:
    """Map keyed frames of a clip onto the master's canvas, grown by ``pad`` (left, top, right, bottom).

    ``lock`` adds a whole-pixel shift per frame that pins the foot line (feet) or centre of mass (x) to
    the master's. Never lock feet on a clip that leaves the ground: it would pull the jump back down.
    """
    job_path = Path(job_path)
    job = validate(read_json(job_path), "job.v1")
    master_doc = pinned_bytes(job_path.parent, job["master"], "master")
    master_path = job_path.parent / job["master"]["path"]
    record = validate(read_json(master_path), "master.v1")
    master = decode_rgba(pinned_bytes(master_path.parent, record["image"], "master image"), "master image")
    if [master.shape[1], master.shape[0]] != record["size"]:
        raise InputError("master.json size does not match its image")
    rest = _foot_and_x(master[..., 3])
    if rest is None:
        raise InputError("the master is empty")
    size = (record["size"][0] + pad[0] + pad[2], record["size"][1] + pad[1] + pad[3])
    sampling = "nearest" if record["sampling"] == "nearest" else "lanczos"
    reference = job["reference"]
    transform: tuple[float, tuple[float, float]] | None = None
    clip_size: tuple[int, int] | None = None
    files: dict[str, bytes | str] = {}
    frames, blank, cut, feet = [], [], [], []
    for index, path in enumerate(frame_files(frames_dir)):
        data = read_bytes(path)
        frame = decode_rgba(data, path.name)
        here = (frame.shape[1], frame.shape[0])
        if transform is None:
            factor = here[0] / reference["size"][0]
            if abs(here[1] / reference["size"][1] - factor) * reference["size"][1] > 1:
                raise InputError(f"frames are {here[0]}x{here[1]}; the reference canvas has another aspect")
            scale = 1 / (factor * reference["scale"])
            transform = scale, tuple(pad[c] - reference["offset"][c] / reference["scale"] for c in (0, 1))
            clip_size = here
        elif here != clip_size:
            raise InputError(f"{path.name} is {here[0]}x{here[1]}, the first frame {clip_size[0]}x{clip_size[1]}")
        out = place(frame, transform[0], transform[1], size, sampling)
        shift = [0, 0]
        pose = _foot_and_x(out[..., 3])
        if pose is None:
            blank.append(index)
        else:
            feet.append(pose[0])
            if "feet" in lock:
                shift[1] = rest[0] + pad[1] - pose[0]
            if "x" in lock:
                shift[0] = int(np.floor(rest[1] + pad[0] - pose[1] + 0.5))
            if any(shift):
                moved = tuple(transform[1][c] + shift[c] for c in (0, 1))
                out = place(frame, transform[0], moved, size, sampling)
            edge = out[..., 3] >= SOLID
            if edge[0].any() or edge[-1].any() or edge[:, 0].any() or edge[:, -1].any():
                if not _touches_edge(master, pad):
                    cut.append(index)
        image = png_bytes(out)
        name = f"frames/{index:03d}.png"
        files[name] = image
        frames.append({"path": name, "sha256": sha256_bytes(image), "sourceSha256": sha256_bytes(data),
                       "shift": shift})
    checks = [check("no-blank-frame", not blank, blank, []),
              check("inside-canvas", not cut, cut, "no frame touches the canvas edge; grow it with --pad")]
    if "feet" in lock and feet:
        travel = (max(feet) - min(feet)) / rest[2]
        checks.append(check("feet-lock-is-not-a-jump", travel <= JUMP_SHARE, round(travel, 3), JUMP_SHARE))
    doc = {"schema": "art2d.registration.v1", "name": job["name"], "jobSha256": sha256_bytes(read_bytes(job_path)),
           "masterSha256": sha256_bytes(master_doc), "size": list(size),
           "anchor": [record["anchor"][0] + pad[0], record["anchor"][1] + pad[1]], "sampling": record["sampling"],
           "transform": {"scale": transform[0], "offset": list(transform[1])}, "locks": sorted(set(lock)),
           "frames": frames, "checks": checks}
    files["registration.json"] = json_text(validate(doc, "registration.v1"))
    return files, checks, {"name": job["name"], "frames": len(frames), "size": list(size)}


def _touches_edge(master: np.ndarray, pad: Sequence[int]) -> bool:
    """A tightly cropped master touches its own canvas edge, so frames may as well."""
    solid = master[..., 3] >= SOLID
    sides = (solid[:, 0], solid[0], solid[:, -1], solid[-1])
    return any(side.any() and not grown for side, grown in zip(sides, pad))
