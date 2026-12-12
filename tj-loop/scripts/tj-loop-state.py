#!/usr/bin/env python3
"""Deterministic state machine for tj-loop supervision.

Owns wake-up tick counting, max_wakeups enforcement, progress.md fingerprinting
(bytes, lines, SHA-256), state transitions (Progressing / No change (1/2) /
Stalled / Approved / Holding / Released / Done / Needs judgment / Unreachable),
multi-worker terminal tracking, and 3-part status log formatting.

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

TERMINAL_JUDGMENTS = {"Done", "Needs judgment", "Unreachable"}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fingerprint_file(path_str: str) -> dict[str, Any]:
    path = Path(path_str)
    if not path.exists():
        return {"exists": False, "bytes": 0, "lines": 0, "sha256": ""}
    data = path.read_bytes()
    lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    digest = hashlib.sha256(data).hexdigest()[:16]
    return {
        "exists": True,
        "bytes": len(data),
        "lines": lines,
        "sha256": digest,
    }


def marker_key(fp: dict[str, Any]) -> str:
    if not fp["exists"]:
        return "missing"
    return f"L{fp['lines']}:{fp['bytes']}B:{fp['sha256']}"


def parse_targets(raw_targets: list[str]) -> dict[str, str]:
    targets: dict[str, str] = {}
    for item in raw_targets:
        if "=" not in item:
            raise ValueError(f"Invalid target '{item}': expected NAME=PROGRESS_PATH")
        name, prog = item.split("=", 1)
        name = name.strip()
        prog = prog.strip()
        if not name or not prog:
            raise ValueError(f"Invalid target '{item}': empty name or path")
        targets[name] = prog
    return targets


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def append_line(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def cmd_init(args: argparse.Namespace) -> int:
    targets = parse_targets(args.target)
    if args.max_wakeups < 1:
        raise ValueError("--max-wakeups must be >= 1")

    state_path = Path(args.state_file)
    log_path = Path(args.log_file)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    state: dict[str, Any] = {
        "version": "1.1.0",
        "wakeup_id": args.wakeup_id,
        "goal": args.goal,
        "max_wakeups": args.max_wakeups,
        "tick": 0,
        "targets": {
            name: {
                "progress_path": prog,
                "last_marker": None,
                "last_judgment": None,
                "resumed_at_marker": None,
                "approved_keys_at_marker": [],
                "terminal": False,
                "holding_on": None,
            }
            for name, prog in targets.items()
        },
    }
    atomic_write_json(state_path, state)

    targets_str = ", ".join(f"{name}={prog}" for name, prog in targets.items())
    meta_line = (
        f"# meta | wake-up: {args.wakeup_id} | goal: {args.goal} "
        f"| max_wakeups: {args.max_wakeups} | targets: {targets_str}"
    )
    log_path.write_text(meta_line + "\n", encoding="utf-8")

    print(json.dumps({"ok": True, "state_file": str(state_path), "log_file": str(log_path), "meta": meta_line}))
    return 0


def evaluate_target(
    tstate: dict[str, Any],
    all_targets: dict[str, Any],
    tick: int,
    max_wakeups: int,
    runtime: str,
    approval_key: str | None,
    holding_on: str | None,
    released: bool,
    verify_cmd: str | None,
) -> tuple[str, str, str]:
    """Return (judgment, action, reason) in exact SKILL.md priority order."""
    fp = fingerprint_file(tstate["progress_path"])
    cur_marker = marker_key(fp)
    prev_marker = tstate["last_marker"]
    marker_moved = prev_marker is not None and cur_marker != prev_marker

    # Reset per-marker intervention tracking when progress.md actually advances.
    if marker_moved:
        tstate["resumed_at_marker"] = None
        tstate["approved_keys_at_marker"] = []

    # 1. Unreachable
    if runtime == "unreachable":
        return "Unreachable", "handoff", "watched session unreachable"

    # 2. Done (explicitly confirmed or optional verify-cmd exits 0)
    if runtime == "done":
        if verify_cmd:
            rc = subprocess.run(verify_cmd, shell=True).returncode
            if rc == 0:
                return "Done", "report_done", "goal verified (verify-cmd exit 0)"
        else:
            return "Done", "report_done", "goal completion confirmed"

    # 3. Hard iteration cap (evaluated BEFORE Holding/Released and Approved)
    if tick >= max_wakeups:
        return "Needs judgment", "handoff", f"max_wakeups ({max_wakeups}) reached without completion"

    # 4. Holding / Released (Direct multi-worker exclusive step)
    if released:
        tstate["holding_on"] = None
        return "Released", "release", "exclusive step cleared; release sent"
    if holding_on:
        predecessor = all_targets.get(holding_on)
        if predecessor and predecessor.get("terminal") and predecessor.get("last_judgment") != "Done":
            tstate["holding_on"] = None
            return (
                "Needs judgment",
                "handoff",
                f"exclusive-step predecessor '{holding_on}' terminated ({predecessor.get('last_judgment')})",
            )
        tstate["holding_on"] = holding_on
        return "Holding", "wait", f"waiting on {holding_on}"

    # 5. Approved (delegated approval not yet granted at current marker)
    if runtime == "delegated_approval":
        key = approval_key or "default"
        if key not in tstate["approved_keys_at_marker"]:
            tstate["approved_keys_at_marker"].append(key)
            return "Approved", "approve", f"delegated approval granted ({key})"
        return "Needs judgment", "handoff", f"same delegated approval repeated at {cur_marker} ({key})"

    # 6. Needs judgment (outside-delegation approval, declined, non-empty input, or post-resume stall)
    if runtime in {"outside_approval", "declined", "non_empty_input", "needs_judgment"}:
        return "Needs judgment", "handoff", f"escalation required ({runtime})"

    already_resumed = tstate["resumed_at_marker"] == cur_marker
    if already_resumed and runtime in {"idle", "blocked_input", "blocked_error"}:
        return "Needs judgment", "handoff", f"no progress after resume at {cur_marker} ({runtime})"

    # 7. Progressing (not blocked, AND baseline OR marker moved OR active tool advancing)
    is_blocked = runtime in {"blocked_input", "blocked_error"}
    if not is_blocked and (prev_marker is None or marker_moved or runtime == "active"):
        reason = "baseline check" if prev_marker is None else ("progress.md moved" if marker_moved else "active tool call")
        return "Progressing", "wait", reason

    # 8. No change (1/2) (not blocked, idle, unchanged, prior judgment != No change (1/2))
    if not is_blocked and runtime == "idle" and not already_resumed and tstate["last_judgment"] != "No change (1/2)":
        return "No change (1/2)", "wait", f"first wake-up with no change at {cur_marker}"

    # 9. Stalled (blocked non-approval OR second consecutive wake-up with no change)
    if not already_resumed:
        tstate["resumed_at_marker"] = cur_marker
        reason = f"blocked ({runtime})" if is_blocked else f"second consecutive wake-up with no change at {cur_marker}"
        return "Stalled", "resume", reason

    return "Needs judgment", "handoff", f"cannot advance at {cur_marker}"


def cmd_tick(args: argparse.Namespace) -> int:
    state_path = Path(args.state_file)
    log_path = Path(args.log_file)
    state = json.loads(state_path.read_text(encoding="utf-8"))

    if args.target not in state["targets"]:
        raise ValueError(f"Unknown target '{args.target}'. Known: {list(state['targets'].keys())}")

    tstate = state["targets"][args.target]
    if tstate["terminal"]:
        result = {
            "target": args.target,
            "skipped": True,
            "tick": state["tick"],
            "max_wakeups": state["max_wakeups"],
            "judgment": tstate["last_judgment"],
            "action": "skip_terminal",
            "all_terminal": all(t["terminal"] for t in state["targets"].values()),
            "remove_wakeup": all(t["terminal"] for t in state["targets"].values()),
        }
        print(json.dumps(result, ensure_ascii=False))
        return 0

    if not args.same_tick:
        state["tick"] += 1

    tick = state["tick"]
    max_wakeups = state["max_wakeups"]
    fp = fingerprint_file(tstate["progress_path"])
    cur_marker = marker_key(fp)

    judgment, action, reason = evaluate_target(
        tstate=tstate,
        all_targets=state["targets"],
        tick=tick,
        max_wakeups=max_wakeups,
        runtime=args.runtime,
        approval_key=args.approval_key,
        holding_on=args.holding_on,
        released=args.released,
        verify_cmd=args.verify_cmd,
    )

    tstate["last_marker"] = cur_marker
    tstate["last_judgment"] = judgment
    if judgment in TERMINAL_JUDGMENTS:
        tstate["terminal"] = True

    all_terminal = all(t["terminal"] for t in state["targets"].values())
    remove_wakeup = all_terminal

    delta = args.delta or reason
    blocker = args.blocker or ("none" if judgment in {"Progressing", "Done", "Released"} else reason)
    next_step = args.next_step or (
        "remove periodic wake-up" if remove_wakeup else f"{action} (check on next wake-up)"
    )

    log_line = (
        f"{utc_now()} | {tick}/{max_wakeups} | {args.target} | {judgment} "
        f"| {tstate['progress_path']} {cur_marker} "
        f"| delta: {delta} | blocker: {blocker} | next: {next_step}"
    )

    atomic_write_json(state_path, state)
    append_line(log_path, log_line)
    if args.report_file:
        append_line(Path(args.report_file), log_line)

    result = {
        "target": args.target,
        "skipped": False,
        "tick": tick,
        "max_wakeups": max_wakeups,
        "marker": cur_marker,
        "judgment": judgment,
        "action": action,
        "reason": reason,
        "all_terminal": all_terminal,
        "remove_wakeup": remove_wakeup,
        "wakeup_id": state["wakeup_id"],
        "log_line": log_line,
    }
    print(json.dumps(result, ensure_ascii=False))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    state = json.loads(Path(args.state_file).read_text(encoding="utf-8"))
    print(json.dumps(state, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Deterministic state machine for tj-loop")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize fresh state JSON and supervisor-log.md")
    p_init.add_argument("--state-file", required=True)
    p_init.add_argument("--log-file", required=True)
    p_init.add_argument("--wakeup-id", required=True)
    p_init.add_argument("--goal", required=True)
    p_init.add_argument("--max-wakeups", type=int, required=True)
    p_init.add_argument("--target", action="append", required=True, help="NAME=PROGRESS_PATH (repeatable)")
    p_init.set_defaults(func=cmd_init)

    p_tick = sub.add_parser("tick", help="Evaluate one wake-up for a target and update state/log")
    p_tick.add_argument("--state-file", required=True)
    p_tick.add_argument("--log-file", required=True)
    p_tick.add_argument("--target", required=True)
    p_tick.add_argument(
        "--runtime",
        required=True,
        choices=[
            "active",
            "idle",
            "blocked_input",
            "blocked_error",
            "delegated_approval",
            "outside_approval",
            "declined",
            "non_empty_input",
            "done",
            "unreachable",
            "needs_judgment",
        ],
    )
    p_tick.add_argument("--approval-key", default=None)
    p_tick.add_argument("--holding-on", default=None)
    p_tick.add_argument("--released", action="store_true")
    p_tick.add_argument("--same-tick", action="store_true", help="Do not increment tick (for 2nd+ worker in same wake-up)")
    p_tick.add_argument("--verify-cmd", default=None, help="Optional shell command that must exit 0 to confirm Done")
    p_tick.add_argument("--delta", default=None, help="3-part report item 1: progress delta")
    p_tick.add_argument("--blocker", default=None, help="3-part report item 2: current blocker")
    p_tick.add_argument("--next-step", default=None, help="3-part report item 3: next action")
    p_tick.add_argument("--report-file", default=None, help="Optional extra file to append status report (e.g. for UNIX cron)")
    p_tick.set_defaults(func=cmd_tick)

    p_status = sub.add_parser("status", help="Print current state JSON")
    p_status.add_argument("--state-file", required=True)
    p_status.set_defaults(func=cmd_status)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
