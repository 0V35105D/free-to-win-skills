"""Zero-sudo Material Maker 1.8 GPU backend shim fixing upstream #1506 and #1373 (stdlib-only, Class 0)."""

from __future__ import annotations

import fcntl
import json
import math
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from .catalog import Catalog, locate_material_maker

SHIM_DATA_DIRS = ("doc", "environments", "examples", "export", "library", "meshes", "nodes")
WAIT_SCRIPT_NAME = "mm_wait_device.gd"
WAIT_SCRIPT_BODY = """extends Node
# Fix upstream RodZill4/material-maker#1506 startup race before parse_args.gd compiles shaders.
const TIMEOUT_MS : int = 30000
func _ready() -> void:
\tvar renderer : Node = get_node_or_null("/root/mm_renderer")
\tif renderer == null:
\t\tprint("mm_wait_device: no /root/mm_renderer")
\t\treturn
\tvar t0 : int = Time.get_ticks_msec()
\twhile Time.get_ticks_msec() - t0 < TIMEOUT_MS:
\t\tvar mutex : Mutex = renderer.get("rendering_mutex")
\t\tif mutex != null and mutex.try_lock():
\t\t\tvar still_running : bool = renderer.get("rendering_thread_running")
\t\t\tvar device = renderer.get("rendering_device")
\t\t\tmutex.unlock()
\t\t\tif device != null and not still_running:
\t\t\t\tbreak
\t\tOS.delay_msec(5)
\tprint("mm_wait_device: ready after %d ms" % (Time.get_ticks_msec() - t0))
"""


class BackendError(RuntimeError):
    """Raised when Material Maker is missing, crashes, times out, or produces invalid output."""


def _shim_root() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg:
        if not Path(xdg).is_absolute():
            raise BackendError(f"XDG_CACHE_HOME must be an absolute path: {xdg!r}")
        return Path(xdg) / "ftw-materials" / "shim"
    home = os.environ.get("HOME", "").strip()
    if home:
        if not Path(home).is_absolute():
            raise BackendError(f"HOME must be an absolute path: {home!r}")
        return Path(home) / ".cache" / "ftw-materials" / "shim"
    raise BackendError("Set XDG_CACHE_HOME or HOME to cache the Material Maker shim.")


def _atomic_write_text(path: Path, text: str) -> None:
    if path.is_symlink():
        raise BackendError(f"Refusing symlinked shim file: {path}")
    if path.is_file() and path.read_bytes() == text.encode("utf-8"):
        return
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(text)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def ensure_shim(mm_bin: Path | None = None, mm_dir: Path | None = None) -> tuple[Path, Path]:
    """Ensure a cached user-space shim exists beside an override.cfg autoload.

    Material Maker's release binary resolves symlinks via realpath and ignores CWD override.cfg,
    so we copy the binary once (refreshed only when size/mtime_ns changes) and symlink data dirs.
    """
    if mm_bin is None or mm_dir is None:
        mm_bin, mm_dir = locate_material_maker()
    if mm_bin is None or mm_dir is None:
        raise BackendError(
            "Material Maker not found. Install material-maker (1.8+) or set MATERIAL_MAKER_BIN."
        )

    shim_dir = _shim_root()
    if shim_dir.is_symlink():
        raise BackendError(f"Refusing symlinked shim directory: {shim_dir}")
    shim_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = shim_dir.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise BackendError(f"Unsafe Material Maker shim directory: {shim_dir}")
    if st.st_mode & 0o022:
        raise BackendError(f"Refusing group/world-writable shim directory: {shim_dir}")
    lock_path = shim_dir / ".shim.lock"
    try:
        lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as exc:
        raise BackendError(f"Cannot safely open shim lock {lock_path}: {exc}") from exc
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        return _prepare_shim(mm_bin, mm_dir, shim_dir)
    finally:
        os.close(lock_fd)


def _prepare_shim(mm_bin: Path, mm_dir: Path, shim_dir: Path) -> tuple[Path, Path]:
    shim_bin = shim_dir / mm_bin.name
    meta_path = shim_dir / "shim_meta.json"
    mm_dir_resolved = mm_dir.resolve()
    if meta_path.is_symlink():
        raise BackendError(f"Refusing symlinked shim file: {meta_path}")

    st = mm_bin.stat()
    fingerprint = {
        "source": str(mm_bin),
        "mm_dir": str(mm_dir_resolved),
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
    }
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}

    if shim_bin.is_symlink() or not shim_bin.is_file() or meta != fingerprint:
        with tempfile.NamedTemporaryFile(dir=shim_dir, delete=False) as tmp:
            tmp_bin = Path(tmp.name)
        try:
            shutil.copy2(mm_bin, tmp_bin)
            tmp_bin.chmod(tmp_bin.stat().st_mode | 0o111)
            os.replace(tmp_bin, shim_bin)
        finally:
            tmp_bin.unlink(missing_ok=True)
        _atomic_write_text(meta_path, json.dumps(fingerprint, indent=2) + "\n")

    for sub in SHIM_DATA_DIRS:
        src = mm_dir_resolved / sub
        dst = shim_dir / sub
        if not src.is_dir():
            if dst.is_symlink():
                dst.unlink()
            elif dst.exists():
                raise BackendError(f"Unexpected non-symlink shim entry: {dst}")
            continue
        src_resolved = src.resolve()
        src_target = str(src_resolved)
        if dst.is_symlink():
            if os.path.realpath(dst) == src_target and os.readlink(dst) == src_target:
                continue
            dst.unlink()
        elif dst.exists():
            if dst.resolve() == src_resolved:
                continue
            raise BackendError(f"Refusing to overwrite non-symlink shim entry: {dst}")
        dst.symlink_to(src_resolved)

    wait_gd = shim_dir / WAIT_SCRIPT_NAME
    _atomic_write_text(wait_gd, WAIT_SCRIPT_BODY)

    override_cfg = shim_dir / "override.cfg"
    # Godot loads autoload scripts by absolute path with forward slashes.
    script_path = wait_gd.resolve().as_posix()
    cfg_body = f'[autoload]\n\nmm_wait_device="*{script_path}"\n'
    _atomic_write_text(override_cfg, cfg_body)

    return shim_bin, shim_dir


PNG_IEND_TAIL = b"IEND\xaeB`\x82"
OUTPUT_SUFFIXES = (
    ".tres", "_albedo.png", "_orm.png", "_normal.png", "_heightmap.png", "_emission.png",
    "_sss.png", "_rough.exr", "_metal.exr", "_displace.exr", "_occlusion.exr",
)


def _expected_godot_orm_files(ptex_abs: Path) -> list[str]:
    """Derive exact filenames Material Maker's Godot 4 ORM target writes from wired ports."""
    stem = ptex_abs.stem
    try:
        from .graph import find_material_node, load_ptex

        doc = load_ptex(ptex_abs)
        mat = find_material_node(doc)
        if not mat:
            return []
        mname = mat.get("name")
        wired = {c.get("to_port") for c in doc.get("connections", []) if c.get("to") == mname}
    except (OSError, ValueError):
        return []
    expected: list[str] = [f"{stem}.tres"]
    if 0 in wired:
        expected.append(f"{stem}_albedo.png")
    if wired & {1, 2, 5}:
        expected.append(f"{stem}_orm.png")
    if 3 in wired:
        expected.append(f"{stem}_emission.png")
    if 4 in wired:
        expected.append(f"{stem}_normal.png")
    if 6 in wired:
        expected.append(f"{stem}_heightmap.png")
    if 8 in wired:
        expected.append(f"{stem}_sss.png")
    return expected


def _png_is_complete(path: Path) -> bool:
    try:
        sz = path.stat().st_size
        if sz < 33:
            return False
        with path.open("rb") as fh:
            fh.seek(-8, os.SEEK_END)
            return fh.read(8) == PNG_IEND_TAIL
    except OSError:
        return False


def _all_expected_ready(out_dir: Path, expected: list[str]) -> bool:
    if not expected:
        return False
    for fname in expected:
        fp = out_dir / fname
        if fp.is_symlink() or not fp.is_file():
            return False
        try:
            if fp.stat().st_size <= 0:
                return False
        except OSError:
            return False
        if fp.suffix.lower() == ".png" and not _png_is_complete(fp):
            return False
    return True


def _snapshot_outputs(out_dir: Path, stem: str) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for suffix in OUTPUT_SUFFIXES:
        fp = out_dir / (stem + suffix)
        if not fp.is_symlink() and fp.is_file():
            try:
                st = fp.stat()
                if st.st_size > 0:
                    snap[fp.name] = (st.st_size, st.st_mtime_ns)
            except OSError:
                pass
    return snap


def _stop_proc(proc: subprocess.Popen[bytes]) -> bool:
    """Reap the child and distinguish our shutdown signals from a racing crash."""
    if proc.poll() is not None:
        return False
    proc.terminate()
    try:
        return proc.wait(timeout=2.0) == -signal.SIGTERM
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.wait() in (-signal.SIGTERM, -signal.SIGKILL)


def _read_log(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _run_once(
    shim_bin: Path,
    ptex_abs: Path,
    out_abs: Path,
    target: str,
    size: int,
    timeout: float,
) -> tuple[int | None, str, bool]:
    # Never use -t: Godot swallows it as --always-on-top. Always pass absolute paths.
    cmd = [
        str(shim_bin),
        "--export-material",
        "--target",
        target,
        "-o",
        str(out_abs),
        "--size",
        str(size),
        str(ptex_abs),
    ]
    stdbuf = shutil.which("stdbuf")
    if stdbuf:
        cmd = [stdbuf, "-oL", "-eL", *cmd]
    stem = ptex_abs.stem
    expected = _expected_godot_orm_files(ptex_abs) if target == "Godot/Godot 4 ORM" else []
    terminated_after_done = False
    with tempfile.NamedTemporaryFile(prefix="mm_out_", suffix=".log") as log_f:
        log_path = Path(log_f.name)
        proc = subprocess.Popen(
            cmd,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            cwd=str(shim_bin.parent),
        )
        try:
            deadline = time.monotonic() + timeout
            done_at: float | None = None
            last_snap: dict[str, tuple[int, int]] = {}
            stable_since: float | None = None

            while proc.poll() is None:
                now = time.monotonic()
                if now >= deadline:
                    raise BackendError(
                        f"Material Maker export timed out after {timeout:.0f}s\n{_read_log(log_path)[-2000:]}"
                    )
                if expected:
                    done = _all_expected_ready(out_abs, expected)
                else:
                    log_txt = _read_log(log_path)
                    done = (
                        "Done\n" in log_txt
                        or log_txt.rstrip().endswith("\nDone")
                        or "Files succesfully exported" in log_txt
                    )
                if done:
                    if done_at is None:
                        done_at = now
                    snap = _snapshot_outputs(out_abs, stem)
                    if snap != last_snap:
                        last_snap = snap
                        stable_since = now
                    # Work around upstream #1373 only after a full second of readiness
                    # and at least half a second without further writes.
                    if snap and stable_since is not None and now - stable_since >= 0.5 and now - done_at >= 1.0:
                        terminated_after_done = _stop_proc(proc)
                        break
                else:
                    done_at = stable_since = None
                    last_snap = {}
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                _stop_proc(proc)
        return proc.returncode, _read_log(log_path), terminated_after_done


def run_export(
    ptex_path: str | Path,
    out_dir: str | Path,
    *,
    size: int = 1024,
    target: str = "Godot/Godot 4 ORM",
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Run Material Maker 1.8 GPU export cleanly with retry on transient shader-compile race."""
    if type(size) is not int or size < 16 or size > 16384:
        raise BackendError(f"Invalid export size {size!r}: expected int between 16 and 16384")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise BackendError(f"Invalid export timeout {timeout!r}: expected finite number > 0")

    ptex_abs = Path(ptex_path).resolve()
    if not ptex_abs.is_file():
        raise BackendError(f"Missing .ptex file: {ptex_abs}")
    out_abs = Path(out_dir).resolve()
    out_abs.mkdir(parents=True, exist_ok=True)

    shim_bin, shim_dir = ensure_shim()
    expected = _expected_godot_orm_files(ptex_abs) if target == "Godot/Godot 4 ORM" else []
    last_log = ""
    last_rc: int | None = None
    stopped_hang = False
    for attempt in range(2):
        # Clear stale outputs before retry so partial files never leak through.
        for suffix in OUTPUT_SUFFIXES:
            fp = out_abs / (ptex_abs.stem + suffix)
            if fp.resolve() == ptex_abs:
                continue
            if fp.is_file() or fp.is_symlink():
                fp.unlink(missing_ok=True)
        last_rc, last_log, stopped_hang = _run_once(shim_bin, ptex_abs, out_abs, target, size, timeout)
        exported = sorted(_snapshot_outputs(out_abs, ptex_abs.stem))
        files_ready = bool(exported) and (not expected or _all_expected_ready(out_abs, expected))
        shader_error = "invalid shader" in last_log.lower()
        if (stopped_hang or last_rc == 0) and files_ready and not shader_error:
            return {
                "ok": True,
                "returncode": last_rc,
                "stopped_after_done": stopped_hang,
                "attempts": attempt + 1,
                "shim_dir": str(shim_dir),
                "files": [str(out_abs / name) for name in exported],
                "log_tail": "\n".join(last_log.splitlines()[-25:]),
            }
        if attempt == 0 and (shader_error or not exported):
            continue
        break

    raise BackendError(
        f"Material Maker export produced no valid output (exit={last_rc})\n"
        + "\n".join(last_log.splitlines()[-30:])
    )


def _cmd_version(cmd: list[str]) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
        out = (proc.stdout or proc.stderr).strip()
        return out.splitlines()[0] if out else None
    except (OSError, subprocess.SubprocessError):
        return None


def doctor() -> dict[str, Any]:
    """Report environment readiness for Material Maker baking, 3D/Godot checks, QA sheets, and video ingest."""
    mm_bin, mm_dir = locate_material_maker()
    cat = Catalog(data_dir=mm_dir, use_installed=mm_dir is not None)
    shim_ok = False
    shim_path = None
    try:
        shim_path = str(_shim_root())
        if mm_bin and mm_dir:
            sb, sd = ensure_shim(mm_bin, mm_dir)
            shim_ok = sb.is_file() and (sd / "override.cfg").is_file()
    except (OSError, BackendError):
        shim_ok = False

    pillow_ok = find_spec("PIL") is not None
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    godot = shutil.which("godot")

    return {
        "material_maker_found": mm_bin is not None,
        "material_maker_bin": str(mm_bin) if mm_bin else None,
        "material_maker_version": _cmd_version([str(mm_bin), "--version"]) if mm_bin else None,
        "catalog_source": cat.source,
        "catalog_nodes": len(cat.nodes),
        "catalog_parse_errors": len(cat.parse_errors),
        "shim_ready": shim_ok,
        "shim_dir": shim_path,
        "pillow_available": pillow_ok,
        "ffmpeg_available": ffmpeg is not None,
        "ffmpeg_version": _cmd_version([ffmpeg, "-version"]) if ffmpeg else None,
        "ffprobe_available": ffprobe is not None,
        "godot_available": godot is not None,
        "godot_version": _cmd_version([godot, "--version"]) if godot else None,
    }
