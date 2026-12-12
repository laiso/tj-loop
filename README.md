# tj-loop

Version: `1.1.0`

![Jerry keeping Tom moving](assets/tom-and-jerry.gif)

Self-healing for a main-task coding-agent session: an external supervisor wakes up periodically, runs a deterministic state script to track ticks and transitions, checks whether the watched session is progressing or stalled, reports status, and takes action to keep the task moving toward its goal.

Like Kubernetes self-healing ("bring the system back when it drifts from the desired state"), the supervisor restores forward progress automatically. The difference is how it recovers: instead of restarting the process and discarding context, it resumes the running session with its context intact.

In the core tj-loop control loop, a scheduler wakes the supervisor to check the watched session (a worker, or an orchestrator driving parallel workers) and its state files:

![How tj-loop works](assets/tj-loop-flow.png)

## Architecture

A tj-loop setup separates scheduling, supervision, optional orchestration, and task execution:

1. **Scheduler** — supplies periodic wake-up (heartbeat), triggering the supervisor on a fixed interval.
2. **Supervisor** — watches the running session on each wake-up, reads its state and state files, runs the deterministic state script (`tj-loop/scripts/tj-loop-state.py`), reports status, and either intervenes (resume instruction or delegated approval) or reports and hands off to the human (acting as the human-facing interface in resident-agent setups).
3. **Orchestrator** *(optional)* — sits between the supervisor and parallel workers, breaking work down and driving the workers.
4. **Worker** — runs the actual task (a single worker, or multiple workers running in parallel).

Three topologies cover most setups:

```text
(1) Basic             (2) Direct multi-worker      (3) Orchestrated
Supervisor            Supervisor                   Supervisor
    │                     ├──► Worker 1                │ (watches top-level progress.md)
    ▼                     ├──► Worker 2                ▼
  Worker                  └──► Worker N            Orchestrator
                                                       ├──► Worker 1
                                                       └──► Worker N
```

- Use **Basic** for a minimal single-worker task (no orchestrator).
- Use **Direct multi-worker** when the task is already split into independent lanes that only need per-worker progress checks and resume instructions.
- Use **Orchestrated** when work requires ongoing decomposition, coordination across workers, or result integration — the supervisor watches only the orchestrator and its top-level `progress.md`, leaving worker management to the orchestrator.

**State files and deterministic state script**: durable state lives in files, not in the supervisor's memory. The watched session appends progress to an append-only progress file (`progress.md` — or, when orchestrated, per-worker progress files/lanes with timestamped rollups appended to a top-level `progress.md` by the orchestrator). On the supervisor side, [tj-loop/scripts/tj-loop-state.py](tj-loop/scripts/tj-loop-state.py) (zero external dependencies, Python 3.9+) owns the deterministic mechanics — tick counting, `max_wakeups` enforcement, `progress.md` SHA-256/byte/line fingerprinting, state transitions, and multi-worker terminal aggregation — persisting `supervisor-state.json` and appending structured 3-part status lines to `supervisor-log.md`. The LLM handles semantic judgment (goal verification, reading blockers, drafting concrete resume instructions and human-facing reports).

### Loop bounds and per-wake-up reporting

Every tj-loop run defines explicit bounds up front on the supervisor side (initialized in `supervisor-state.json` and line 1 `# meta` of `supervisor-log.md`):

- **Goal and completion criteria**: what observable state in `progress.md` and session output (plus optional `--verify-cmd`) counts as `Done`.
- **Iteration cap (`max_wakeups`)**: hard upper limit on periodic wake-ups owned by the supervisor (evaluated before `Holding`/`Approved`) so a run never loops forever. Reaching `max_wakeups` without completion triggers a report and handoff (`Needs judgment`) and removes the wake-up.
- **Action or stop on no-change**: on the first unblocked wake-up with no progress change (`No change (1/2)`), report status and allow 1 tick of observation grace. On the second consecutive wake-up with no change — or immediately when blocked — the supervisor either takes a concrete action toward the goal (sends one resume instruction with the last state and concrete next step, or grants a delegated approval) or, if it cannot move the task forward, reports to the human and removes the periodic wake-up.
- **Per-wake-up status report**: on every wake-up (including `Progressing` and `No change (1/2)`), the supervisor reports (1) whether the task moved closer to the goal (`delta`), (2) what is blocked or stalled (`blocker`), and (3) what it will do next (`next`). In Separated (UNIX cron) setups where stdout is not visible to the human, pass `--report-file <path>` or pipe `supervisor-log.md` to a notification hook. Silent monitoring on no-change is not allowed.

The transport between supervisor and watched session is pluggable: a terminal multiplexer (`tmux`, `Herdr` — a terminal multiplexer for coding agents, `Orca`, etc.) or a native channel (Claude Code `SendMessage`, ACP, RPC, or HTTP server API).

### Scheduler and periodic wake-up

The scheduler and the supervisor do not have to be the same process:

- **Separated** — an external scheduler such as UNIX cron starts a fresh supervisor session on every wake-up (tick) while the worker keeps its single long-running session. State files (`supervisor-state.json` / `supervisor-log.md`) carry the supervisor's context across ticks.
- **In-session** — a built-in loop inside the supervisor session, such as Claude Code `/loop` (or similar runtime-native schedulers like OpenCode `/schedule`). Runs only while that session stays alive.
- **Resident agent built-in cron** — a scheduler built into a resident agent (such as Muse — a resident personal agent — or OpenClaw Gateway cron) that wakes the supervisor without losing its session context.
- **Host process timer** — a timer loop in a parent program that hosts a worker child process over RPC or ACP.

When the supervisor's runtime has a built-in scheduler, prefer it over OS cron so the supervisor keeps its session context. Register the periodic wake-up when starting a tj-loop run, and remove it when the state script reports `"remove_wakeup": true`.

### Terminology

- **Supervisor** — follows the LangGraph multi-agent supervisor pattern (an agent that reads state and decides whether to resume, approve within delegated permissions, or hand off), rather than a rule-based process restarter such as Erlang/OTP or `supervisord`.
- **Orchestrator** and **Worker** — follow Anthropic's orchestrator-workers pattern and standard process terminology (as in Celery or nginx).
- **Periodic wake-up (heartbeat)** — periodic wake-up is the factual term used throughout; "heartbeat" is noted on first mention because it is commonly used for this concept in agent runtimes and skills.

## Relation to the Ralph loop and `/goal`

- **Ralph loop** ([Geoffrey Huntley](https://ghuntley.com/ralph/)) — tj-loop started as an extension of the Ralph loop. The Ralph loop makes no judgment and restarts the worker in a fresh session on every iteration. tj-loop builds on that by keeping the worker's session and context intact, and adding an external supervisor (backed by a deterministic state script) that judges whether the watched session is `Progressing`, `No change (1/2)` (first unblocked wake-up with no change — logged and reported with 1-tick observation grace), `Approved` (delegated permission granted), `Holding` / `Released` (direct multi-worker exclusive step), `Stalled` (second consecutive wake-up with no change, or blocked on non-approval input/error), `Done`, `Needs judgment` (including hitting `max_wakeups`), or `Unreachable` (never treating an unreachable session as `Done`). When the scheduler and supervisor are separated, the "fresh session per tick + state in files" pattern is applied to the supervisor instead of the worker.
- **`/goal`** — many coding agents provide an in-session `/goal` loop that keeps taking turns inside the same session until a goal condition is met. That continuation lives *inside* the session: if the session itself stalls, blocks, or exits, nothing inside it can resume it. tj-loop supplies continuation from *outside* via periodic wake-up. It can be paired with `/goal`, and it works equally well when the worker has no `/goal` at all.

## Examples

### 1. Minimal task (`Basic`: supervisor + 1 worker, no orchestrator)

A single long task with no orchestrator and no terminal multiplexer:

- **Scheduler**: Claude Code `/loop` (every 10 minutes)
- **Supervisor**: Claude Code session (`max_wakeups: 12` enforced by `scripts/tj-loop-state.py`)
- **Worker**: 1 background Claude Code session (`claude --bg`)
- **State files**: `progress.md` / `supervisor-state.json` / `supervisor-log.md`

```text
Human
  │ sets goal, done criteria & max_wakeups
Supervisor (Claude Code + tj-loop-state.py) ◄── periodic wake-up ── Scheduler (/loop)
  │  ├── updates: supervisor-state.json & supervisor-log.md (3-part status report)
  │  └── reads: progress.md
  │ ListAgents / SendMessage
Worker (Claude Code --bg)
     └── appends: progress.md
```

### 2. Large-scale task (`Orchestrated`: orchestrator + multiple workers)

A parallelized multi-lane task using a resident supervisor, an orchestrator, and parallel workers:

- **Scheduler**: Muse built-in cron (every 15 minutes)
- **Supervisor**: Muse (a resident personal agent facing the human; `max_wakeups: 24` enforced by `scripts/tj-loop-state.py`)
- **Orchestrator**: Claude Code
- **Workers**: Codex (× N)
- **Multiplexer**: Herdr (a terminal multiplexer for coding agents)
- **State files**: top-level `progress.md` / per-worker progress files / `supervisor-state.json` / `supervisor-log.md`

```text
Human
  │ conversation (goal, done criteria & max_wakeups)
Supervisor (Muse + tj-loop-state.py) ◄── periodic wake-up ── Scheduler (Muse built-in cron)
  │  ├── updates: supervisor-state.json & supervisor-log.md (3-part status report)
  │  └── reads: top-level progress.md
  │ instructions / status checks (via Herdr)
Orchestrator (Claude Code)
  │  └── appends rollups: top-level progress.md
  │ parallel (via Herdr)
Workers (Codex) × N
     └── append: per-worker progress files (or lanes)
```

## Minimal requirements

1. A watched session (worker or orchestrator) is running a task with a defined goal and completion criteria.
2. A supervisor runs on a periodic wake-up (an in-session loop such as Claude Code `/loop`, a resident agent's built-in cron, an external scheduler such as UNIX cron, or a host process timer) with a supervisor-enforced `max_wakeups` cap (via `scripts/tj-loop-state.py`).
3. The supervisor can read the watched session's state, output, and state files, and emit a 3-part status report on every wake-up.
4. The supervisor can deliver a resume instruction (or delegated approval) the watched session will pick up — or report and remove the wake-up when it cannot advance the task.

Everything else (dashboards, scoring gates, custom notifications) is an implementation detail of a particular setup.

## For agents

The instructions a supervisor session follows live in the tj-loop skill: [tj-loop/SKILL.md](tj-loop/SKILL.md) holds the common rules, [tj-loop/scripts/tj-loop-state.py](tj-loop/scripts/tj-loop-state.py) provides the deterministic state machine, and the per-environment adapters live in the `tj-loop/adapters/` subdirectory. To install from the repository root, copy the inner `tj-loop/` directory into your skills directory (for Claude Code: `mkdir -p ~/.claude/skills && cp -r ./tj-loop ~/.claude/skills/`, resulting in `~/.claude/skills/tj-loop/SKILL.md`).

## References

- [codex-whip](https://github.com/agticorp/codex-whip) by agticorp — the closest prior work we found in a survey on 2026-11-19: a manager LLM, woken periodically, reads a Codex session's state via tmux and injects continuations.
- [Ralph loop](https://ghuntley.com/ralph/) by Geoffrey Huntley — the starting point this pattern builds on.
- [Building Effective Agents](https://www.anthropic.com/engineering/building-effective-agents) by Anthropic — source of the orchestrator-workers pattern terminology.
- [LangGraph Supervisor](https://github.com/langchain-ai/langgraph-supervisor-py) — prior art for the supervisor agent terminology.
- [Claude Code Scheduled Tasks (`/loop`)](https://code.claude.com/docs/en/scheduled-tasks) — in-session periodic wake-up documentation.
- [OpenClaw Cron Jobs](https://docs.claw.so/engine/automation/cron-jobs/) — resident-agent Gateway cron documentation.
