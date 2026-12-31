#!/usr/bin/env python3
"""The only paid-media CLI in the suite.

  quote            offline and free: price one request and write media_quotes/<id>.json
  submit <id>      spends money or quota: a person runs this in their own terminal
  prices           show the pinned price table
  verify-ledger    check the hash chain and show committed spend
  sync-disclosure  refresh docs/ai-assets.md from the ledger

Exit codes: 0 done, 2 refused before anything was sent, 3 sent but not completed.
"""

from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import os
import re
import secrets
import shutil
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from media_router import Refused, canonical, providers, sha256_hex  # noqa: E402
from media_router.ledger import DISCLOSURE_REL, Ledger, Session, sync_disclosure  # noqa: E402
from media_router.prices import PRICE_TABLE, check_fresh, show, worst_case  # noqa: E402

QUOTES_DIR = "media_quotes"
OUTPUT_DIR = "media_out"
QUOTE_TTL = timedelta(hours=24)
MAX_TAKES = 10
MAX_REFERENCE_BYTES = 20 * 1024 * 1024
REFERENCE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
CAP_ENV = {"usd_micros": "FTW_CLASS1_CAP_USD", "calls": "FTW_CLASS1_CAP_CALLS"}
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _stdin_is_tty() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


@dataclass
class Deps:
    """Test seams. They are Python arguments on purpose: no flag or environment variable reaches them."""

    isatty: Callable[[], bool] = _stdin_is_tty
    environ: dict[str, str] = field(default_factory=lambda: dict(os.environ))
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    table: dict[str, Any] = field(default_factory=lambda: PRICE_TABLE)
    base_urls: dict[str, str] = field(default_factory=dict)
    job_options: dict[str, Any] = field(default_factory=dict)


def _read_reference(root: Path, rel: str) -> tuple[dict[str, str], tuple[str, bytes]]:
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise Refused(f"reference {rel!r} is outside the project")
    if path.suffix.lower() not in REFERENCE_SUFFIXES:
        raise Refused(f"reference {rel!r} must be one of {', '.join(REFERENCE_SUFFIXES)}")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise Refused(f"cannot read reference {rel!r}: {exc.strerror}") from exc
    if not 0 < len(data) <= MAX_REFERENCE_BYTES:
        raise Refused(f"reference {rel!r} must be between 1 byte and {MAX_REFERENCE_BYTES} bytes")
    media_type = mimetypes.guess_type(path.name)[0] or f"image/{path.suffix.lower()[1:]}"
    return {"path": path.relative_to(root).as_posix(), "sha256": sha256_hex(data)}, (media_type, data)


def build_plan(
    root: Path,
    session: Session,
    deps: Deps,
    *,
    provider: str,
    operation: str,
    model: str,
    tier: str,
    params: dict[str, str],
    prompt: str,
    references: list[str],
    mesh: str | None,
    takes: int,
    created_at: str,
    nonce: str,
) -> tuple[dict[str, Any], list[tuple[str, bytes]]]:
    """Validate and price a request. submit rebuilds the plan the same way and compares it to the quote."""
    adapter = providers.get(provider)
    if operation not in adapter.operations:
        raise Refused(f"{provider} has no operation {operation!r}; choose one of {', '.join(adapter.operations)}")
    spec = adapter.operations[operation]
    allowed = adapter.params(operation, model)
    unknown = sorted(set(params) - set(allowed))
    if unknown:
        hint = "; textures need a finished mesh first, then operation 'retexture'" if spec.kind == "mesh" else ""
        raise Refused(f"unknown parameter for {provider} {operation}: {', '.join(unknown)}{hint}")
    full = {name: params.get(name, default) for name, (_values, default) in allowed.items()}
    for name, value in full.items():
        if value not in allowed[name][0]:
            raise Refused(f"{name}={value!r} is not allowed for {provider} {operation}")
    low, high = spec.prompt_chars
    if not low <= len(prompt.strip()) or len(prompt) > high:
        raise Refused(f"{provider} {operation} takes a prompt of {low} to {high} characters")
    if len(references) != spec.references:
        raise Refused(f"{provider} {operation} takes exactly {spec.references} --reference file(s)")
    if type(takes) is not int or not 1 <= takes <= MAX_TAKES:
        raise Refused(f"takes must be between 1 and {MAX_TAKES}")
    mesh_plan = None
    if spec.needs_mesh:
        found = session.finished_mesh(mesh or "")
        if found is None:
            raise Refused("mesh first: --mesh must be the task ID or file SHA-256 of a finished mesh in this ledger")
        mesh_plan = {"task_id": found["task_id"], "sha256": found["sha256"]}
    elif mesh:
        raise Refused(f"{provider} {operation} does not take --mesh")
    unit, amount = worst_case(
        deps.table,
        deps.now(),
        provider=provider,
        model=model,
        tier=tier,
        operation=operation,
        params=full,
        prompt=prompt,
        takes=takes,
    )
    read = [_read_reference(root, rel) for rel in references]
    plan = {
        "schema": "class1_quote.v1",
        "provider": provider,
        "operation": operation,
        "model": model,
        "tier": tier,
        "params": full,
        "prompt_sha256": sha256_hex(prompt),
        "references": [info for info, _ in read],
        "mesh": mesh_plan,
        "takes": takes,
        "unit": unit,
        "worst_case": amount,
        "price_table_date": deps.table["date"],
        "price_table_sha256": sha256_hex(canonical(deps.table)),
        "ledger_id": session.ledger_id,
        "created_at": created_at,
        "expires_at": (_parse_time(created_at) + QUOTE_TTL).strftime(TIME_FORMAT),
        "nonce": nonce,
    }
    return plan, [content for _, content in read]


def _parse_time(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)


def cmd_quote(args: argparse.Namespace, root: Path, deps: Deps) -> int:
    params: dict[str, str] = {}
    for pair in args.param:
        name, eq, value = pair.partition("=")
        if not eq or name in params:
            raise Refused(f"--param must be NAME=VALUE, once per name (got {pair!r})")
        params[name] = value
    ledger = Ledger(root, deps.now)
    quotes = root / QUOTES_DIR
    ledger.ensure(quotes_exist=lambda: any(quotes.glob("*.json")))
    with ledger.locked() as session:
        plan, _ = build_plan(
            root,
            session,
            deps,
            provider=args.provider,
            operation=args.operation,
            model=args.model,
            tier=args.tier,
            params=params,
            prompt=args.prompt,
            references=args.reference,
            mesh=args.mesh,
            takes=args.takes,
            created_at=deps.now().strftime(TIME_FORMAT),
            nonce=secrets.token_hex(8),
        )
    digest = sha256_hex(canonical(plan))
    quote = {"quote_id": digest[:16], "plan_sha256": digest, "plan": plan, "prompt": args.prompt}
    quotes.mkdir(exist_ok=True)
    with open(quotes / f"{digest[:16]}.json", "x", encoding="utf-8") as fh:
        fh.write(json.dumps(quote, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "quote_id": digest[:16],
                "plan_sha256": digest,
                "worst_case": show(plan["unit"], plan["worst_case"]),
                "price_table_date": plan["price_table_date"],
                "expires_at": plan["expires_at"],
                "next": f"Ask the user to run this in their own terminal: "
                f"python3 tools/media_router/class1.py submit {digest[:16]}",
            },
            indent=2,
        )
    )
    return 0


def _load_quote(
    root: Path, session: Session, deps: Deps, quote_id: str
) -> tuple[dict[str, Any], str, str, list[tuple[str, bytes]]]:
    if not re.fullmatch(r"[0-9a-f]{16}", quote_id):
        raise Refused("quote ID must be the 16 hex characters printed by 'quote'")
    try:
        quote = json.loads((root / QUOTES_DIR / f"{quote_id}.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise Refused(f"no quote {quote_id} in this project") from exc
    except (OSError, ValueError) as exc:
        raise Refused(f"quote {quote_id} is unreadable: {exc}") from exc
    try:
        plan, prompt, digest = quote["plan"], quote["prompt"], quote["plan_sha256"]
        if sha256_hex(canonical(plan)) != digest or quote["quote_id"] != digest[:16] or quote_id != digest[:16]:
            raise Refused("quote does not match its plan_sha256")
        if sha256_hex(prompt) != plan["prompt_sha256"]:
            raise Refused("prompt does not match the SHA-256 in the quote")
        if session.reserved(quote_id):
            raise Refused(f"quote {quote_id} was already used; make a new quote")
        created = _parse_time(plan["created_at"])
        if not created - timedelta(minutes=5) <= deps.now() < created + QUOTE_TTL:
            raise Refused(f"quote {quote_id} has expired; make a new quote")
        rebuilt, references = build_plan(
            root,
            session,
            deps,
            references=[r["path"] for r in plan["references"]],
            mesh=plan["mesh"] and plan["mesh"]["task_id"],
            prompt=prompt,
            **{
                k: plan[k]
                for k in ("provider", "operation", "model", "tier", "params", "takes", "created_at", "nonce")
            },
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise Refused(f"quote {quote_id} is malformed") from exc
    changed = sorted(k for k in rebuilt.keys() | plan.keys() if rebuilt.get(k) != plan.get(k))
    if changed:
        raise Refused(f"quote no longer matches this project ({', '.join(changed)} changed); make a new quote")
    return plan, digest, prompt, references


def _cap(unit: str, environ: dict[str, str]) -> int:
    name = CAP_ENV[unit]
    try:
        cap = Decimal(environ[name].strip())
        if not cap.is_finite() or cap <= 0:
            raise ValueError
        return int(cap * 1_000_000) if unit == "usd_micros" else int(cap)
    except (KeyError, ValueError, InvalidOperation) as exc:
        raise Refused(f"set {name} in this terminal to the most this project may ever commit") from exc


def _save(result: providers.Result, target: Path, *, allow_http: bool) -> str:
    """Write the asset next to its siblings and return its SHA-256. The API key is never sent here."""
    if result.path is None:
        if result.data is not None:
            target.write_bytes(result.data)
        else:
            scheme = urllib.parse.urlsplit(result.url or "").scheme
            if scheme != "https" and not (allow_http and scheme == "http"):
                raise ValueError("asset URL is not https")
            part = target.with_suffix(".part")
            with urllib.request.urlopen(result.url, timeout=120) as resp, open(part, "wb") as fh:
                shutil.copyfileobj(resp, fh)
                size = resp.headers.get("Content-Length")
                if size is not None and fh.tell() != int(size):
                    raise ValueError(f"download stopped at {fh.tell()} of {size} bytes")
            part.replace(target)
    return sha256_hex(target.read_bytes())


def _run_takes(
    ledger: Ledger, root: Path, deps: Deps, adapter: providers.Provider, key: str, quote_id: str, plan: dict[str, Any],
    prompt: str, references: list[tuple[str, bytes]],
) -> tuple[str, int]:
    """Send each take once. Return the final status and what to charge against the cap."""
    per_take = plan["worst_case"] // plan["takes"]
    out_dir = root / OUTPUT_DIR / quote_id
    base_url = deps.base_urls.get(adapter.name, adapter.base_url)
    charged, status = 0, "completed"
    for take in range(1, plan["takes"] + 1):
        task: dict[str, str] = {}

        def save_task(task_id: str) -> None:
            print(f"take {take}: provider task {task_id}", file=sys.stderr)
            with ledger.locked() as session:
                session.append("task", quote_id=quote_id, take=take, task_id=task_id)
            task["id"] = task_id

        job = providers.Job(
            plan=plan, prompt=prompt, references=references, key=key, base_url=base_url, environ=deps.environ,
            out_dir=out_dir, take=take, save_task=save_task, **deps.job_options,
        )
        try:
            result = adapter.execute(job)
        except providers.Rejected as exc:
            _say(f"take {take} was rejected without charge: {exc}", key)
            return ("partial" if take > 1 else "rejected"), charged
        except providers.TaskFailed as exc:
            _say(f"take {take} failed: {exc}", key)
            return ("partial" if take > 1 else "failed"), charged + (per_take if exc.charged is None else exc.charged)
        except Exception as exc:  # anything unexplained after sending may have been billed
            _say(f"take {take} has an unknown outcome, so the full reservation stays: {exc}", key)
            return "ambiguous", max(plan["worst_case"], charged)
        charged += per_take if result.charged is None else result.charged
        target = out_dir / f"take-{take}{adapter.operations[plan['operation']].suffix}"
        path, digest = None, None
        for attempt in range(3):
            try:
                digest = _save(result, target, allow_http=base_url.startswith("http://127.0.0.1"))
                path = target.relative_to(root).as_posix()
                break
            except (OSError, ValueError, http.client.HTTPException) as exc:
                _say(f"take {take}: saving the asset failed: {type(exc).__name__}: {exc}", key)
                if attempt < 2:
                    job.sleep(job.poll_interval)
        if path is None:
            status = "paid, not saved"
        with ledger.locked() as session:
            session.append("output", quote_id=quote_id, take=take, task_id=task.get("id"), path=path, sha256=digest)
        print(f"take {take}: {path or 'not saved; fetch it from the provider dashboard'}")
    return status, charged


def _say(message: str, key: str) -> None:
    print(message.replace(key, "[key]") if key else message, file=sys.stderr)


def cmd_submit(args: argparse.Namespace, root: Path, deps: Deps) -> int:
    env = deps.environ
    if env.get("CLAUDE_CODE_REMOTE", "").strip().lower() not in ("", "0", "false"):
        raise Refused("submit never runs in a remote session")
    if env.get("CLAUDECODE", "").strip().lower() not in ("", "0", "false"):
        raise Refused("submit never runs inside a Claude Code agent session (CLAUDECODE is set)")
    if not deps.isatty():
        raise Refused("submit needs a person at an interactive terminal")
    if "FORGE_ROUTE_MEDIA_FAKE" in env:
        raise Refused("FORGE_ROUTE_MEDIA_FAKE is not supported; unset it")
    ledger = Ledger(root, deps.now)
    with ledger.locked() as session:
        plan, digest, prompt, references = _load_quote(root, session, deps, args.quote_id)
        adapter = providers.get(plan["provider"])
        unit, amount = plan["unit"], plan["worst_case"]
        cap, committed = _cap(unit, env), session.committed(unit)
        if committed + amount > cap:
            raise Refused(
                f"cap breach: {show(unit, committed)} committed + {show(unit, amount)} worst case "
                f"is over the {show(unit, cap)} cap"
            )
        key = adapter.check_ready(env)
        print(
            f"{plan['provider']} {plan['model']} {plan['operation']}, {plan['takes']} take(s), "
            f"worst case {show(unit, amount)}\nprompt: {prompt!r}",
            file=sys.stderr,
        )
        (root / OUTPUT_DIR / args.quote_id).mkdir(parents=True)
        session.append(
            "reserve",
            quote_id=args.quote_id,
            plan_sha256=digest,
            provider=plan["provider"],
            model=plan["model"],
            operation=plan["operation"],
            prompt_sha256=plan["prompt_sha256"],
            takes=plan["takes"],
            unit=unit,
            amount=amount,
        )
    try:
        status, charged = _run_takes(ledger, root, deps, adapter, key, args.quote_id, plan, prompt, references)
        with ledger.locked() as session:
            session.append("reconcile", quote_id=args.quote_id, status=status, charged=charged)
            try:
                sync_disclosure(root, session)
            except (Refused, OSError, UnicodeDecodeError) as exc:
                print(f"{DISCLOSURE_REL} was not updated: {exc}", file=sys.stderr)
    except Exception as exc:
        _say(f"SENT, NOT RECORDED: {exc}. The full {show(unit, amount)} reservation stays in the ledger.", key)
        return 3
    print(f"{status}: {show(unit, charged)} charged against the cap")
    return 0 if status == "completed" else 3


def cmd_prices(args: argparse.Namespace, root: Path, deps: Deps) -> int:
    table = deps.table
    print(f"price table {table['date']} (refused after {table['max_age_days']} days)")
    for row in table["rows"]:
        print(f"\n{row['provider']}  {row['model']}  tier={row['tier']}  {row['operation']}")
        for key, amount in row["per_take"].items():
            label = ", ".join(f"{k}={v}" for k, v in zip(row["key"], key.split("|"))) or "any"
            print(f"  {show(row['unit'], amount):>12}  {label}")
    for name, source in table["sources"].items():
        print(f"\nsource {name}: {source}", end="")
    print()
    check_fresh(deps.now(), table)
    return 0


def cmd_verify_ledger(args: argparse.Namespace, root: Path, deps: Deps) -> int:
    with Ledger(root, deps.now).locked() as session:
        totals = " and ".join(show(u, session.committed(u)) for u in CAP_ENV)
        print(f"ledger OK: {len(session.entries)} entries, {totals} committed, head {session.entries[-1]['hash']}")
    return 0


def cmd_sync_disclosure(args: argparse.Namespace, root: Path, deps: Deps) -> int:
    with Ledger(root, deps.now).locked() as session:
        changed = sync_disclosure(root, session)
    print(f"{DISCLOSURE_REL} {'updated' if changed else 'already current'}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, func: Callable[..., int]) -> argparse.ArgumentParser:
        p = sub.add_parser(name)
        p.add_argument("--root", default=".", help="game project root (default: current directory)")
        p.set_defaults(func=func)
        return p

    quote = add("quote", cmd_quote)
    quote.add_argument("--provider", required=True)
    quote.add_argument("--operation", required=True)
    quote.add_argument("--model", required=True, help="exact pinned model from 'prices'")
    quote.add_argument("--tier", default="standard")
    quote.add_argument("--prompt", default="")
    quote.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    quote.add_argument("--reference", action="append", default=[], metavar="FILE")
    quote.add_argument("--mesh", help="retexture only: task ID or SHA-256 of a finished mesh")
    quote.add_argument("--takes", type=int, default=1)
    add("submit", cmd_submit).add_argument("quote_id")
    add("prices", cmd_prices)
    add("verify-ledger", cmd_verify_ledger)
    add("sync-disclosure", cmd_sync_disclosure)
    return parser


def main(argv: list[str] | None = None, deps: Deps | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.func(args, Path(args.root).resolve(), deps or Deps())
    except (Refused, OSError, UnicodeError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
