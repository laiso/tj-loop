# tj-loop

Version: `1.1.0`

![Jerry keeping Tom moving](assets/tom-and-jerry.gif)

Self-healing for a main-task coding-agent session: an external supervisor wakes up periodically, checks whether the worker is progressing or stalled, and sends a resume instruction when it stalls.

Like Kubernetes self-healing ("bring the system back when it drifts from the desired state"), the supervisor restores forward progress automatically. The difference is how it recovers: instead of restarting the process and discarding context, it resumes the running session with its context intact.

![How tj-loop works](assets/tj-loop-flow.png)

## Architecture

A tj-loop setup separates scheduling, supervision, optional orchestration, and task execution:

1. **Scheduler** — supplies periodic wake-up (heartbeat), triggering the supervisor on a fixed interval.
2. **Supervisor** — faces the human. On each wake-up, it reads the watched session's state and state files, judges progress, and sends a resume instruction or hands off to the human.
3. **Orchestrator** *(optional)* — sits between the supervisor and workers in a terminal multiplexer or over RPC/ACP. Breaks work down and drives the workers.
4. **Worker** — runs the actual task (a single worker, or multiple workers running in parallel).

The basic shape is two roles: a **supervisor** and a **worker**. When parallelizing work, place an **orchestrator** in between — the supervisor watches and resumes the orchestrator, and the orchestrator drives each worker. A supervisor can also watch multiple workers directly.

**State files** hold all durable state: the worker appends progress to a progress file (`progress.md`), and the supervisor appends one line per judgment or intervention to its own log (`supervisor-log.md`). Because state lives in files rather than the supervisor's memory, a fresh supervisor session can pick up where the previous wake-up left off.

tj-loop defines the contract between the supervisor and what it watches (state in files, at most one resume instruction per stall, handoff to the human on completion or when judgment is needed). The transport is pluggable: a terminal multiplexer (tmux, Herdr, Rex, Orca, etc.) or a native channel (Claude Code `SendMessage`, ACP, RPC, or HTTP server API).

### Scheduler and periodic wake-up

The scheduler and the supervisor do not have to be the same process:

- **Separated** — an external scheduler such as UNIX cron starts a fresh supervisor session on every wake-up while the worker keeps its single long-running session. State files carry the supervisor's context across ticks.
- **In-session** — a built-in loop inside the supervisor session, such as Claude Code `/loop` or OpenCode `/schedule`. Runs only while that session stays alive.
- **Resident agent built-in cron** — a scheduler built into a resident agent (such as Muse or OpenClaw Gateway cron) that wakes the supervisor without losing its session context.
- **Host process timer** — a timer loop in a parent program that hosts a worker child process over RPC or ACP.

When the supervisor's runtime has a built-in scheduler, prefer it over OS cron so the supervisor keeps its session context. Register the periodic wake-up when starting a tj-loop run, and remove it when the task finishes or is handed off to the human.

### Terminology

- **Supervisor** — follows the LangGraph supervisor pattern (an agent that reads state and decides whether to resume or hand off), rather than a rule-based process restarter such as Erlang/OTP or `supervisord`.
- **Orchestrator** and **Worker** — follow Anthropic's orchestrator-workers pattern and standard process terminology (as in Celery or nginx).
- **Periodic wake-up (heartbeat)** — periodic wake-up is the factual term used throughout; "heartbeat" is noted on first mention for compatibility with existing files.

## Relation to the Ralph loop and `/goal`

- **Ralph loop** ([Geoffrey Huntley](https://ghuntley.com/ralph/)) — tj-loop started as an extension of the Ralph loop. The Ralph loop makes no judgment and restarts the worker in a fresh session on every iteration. tj-loop builds on that by keeping the worker's session and context intact, and adding an external supervisor that judges whether the worker is progressing, stalled, done, or needs human judgment. When the scheduler and supervisor are separated, the "fresh session per tick + state in files" pattern is applied to the supervisor instead of the worker.
- **`/goal`** — many coding agents provide an in-session `/goal` loop that keeps taking turns inside the same session until a goal condition is met. That continuation lives *inside* the session: if the session itself stalls, blocks, or exits, nothing inside it can resume it. tj-loop supplies continuation from *outside* via periodic wake-up. It can be paired with `/goal`, and it works equally well when the worker has no `/goal` at all.

## Example setup

One concrete setup using a resident supervisor, an orchestrator, and parallel workers:

- **Scheduler**: Muse built-in cron (every 15 minutes)
- **Supervisor**: Muse (resident agent facing the human)
- **Orchestrator**: Claude Code
- **Workers**: Codex (× N)
- **Multiplexer**: Herdr
- **State files**: `progress.md` / `supervisor-log.md`

```text
Human
  │ conversation
Supervisor (Muse) ◄── periodic wake-up ── Scheduler (Muse built-in cron)
  │ instructions / status checks
Orchestrator (Claude Code) ── Multiplexer (Herdr)
  │ parallel
Workers (Codex) × N
  │ write progress
State files (progress.md / supervisor-log.md)
```

## Minimal requirements

1. A worker (or orchestrator) session is running a task on its own.
2. A supervisor runs on a periodic wake-up — an in-session loop (`/loop`, `/schedule`), an external cron (UNIX cron or a resident agent's built-in cron), or a host process timer.
3. The supervisor can read the running session's state, output, and state files.
4. The supervisor can deliver a resume instruction the session will pick up.

Everything else (goal files, reports, dashboards, scoring gates) is an implementation detail of a particular setup.

## For agents

The instructions a supervisor session follows live in the tj-loop skill: [tj-loop/SKILL.md](tj-loop/SKILL.md) holds the common rules, and the per-environment adapters sit beside it in the same directory. To install, copy the `tj-loop` directory into your skills directory (for Claude Code, `~/.claude/skills/`).

## References

- [codex-whip](https://github.com/agticorp/codex-whip) by agticorp — the closest prior work we found in a survey on 2026-11-19: a manager LLM, woken periodically, reads a Codex session's state via tmux and injects continuations.
- [Ralph loop](https://ghuntley.com/ralph/) by Geoffrey Huntley — the starting point this pattern builds on.
- [Claude Code Scheduled Tasks (`/loop`)](https://code.claude.com/docs/en/scheduled-tasks) — in-session periodic wake-up documentation.
- [OpenClaw Cron Jobs](https://docs.claw.so/engine/automation/cron-jobs/) — resident-agent Gateway cron documentation.
