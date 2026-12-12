# tj-loop

Version: `1.1.0`

![Jerry keeping Tom moving](assets/tom-and-jerry.gif)

Self-healing for a main-task coding-agent session: an external supervisor wakes up periodically, checks whether the watched session is progressing or stalled, reports status, and takes action to keep the task moving toward its goal.

Like Kubernetes self-healing ("bring the system back when it drifts from the desired state"), the supervisor restores forward progress automatically. The difference is how it recovers: instead of restarting the process and discarding context, it resumes the running session with its context intact.

In the core tj-loop control loop, the human talks only to the supervisor. The supervisor itself does no task work: it starts (or attaches to) an external, independent watched session, sets up the periodic wake-up schedule, and wakes up on that schedule to judge progress, report status, and send resume instructions when stalled:

![How tj-loop works](assets/tj-loop-flow.png)

## Architecture

A tj-loop setup separates human interaction, scheduling, supervision, optional orchestration, and task execution across **independent sessions**:

- **The human talks only to the supervisor.** The human gives the goal, completion criteria, and any delegated permissions to the supervisor — never directly to workers or the orchestrator — and receives status reports, completion summaries, and handoffs from the supervisor.
- **Setting up the schedule (`cron` / `/loop` / built-in cron / timer) is the supervisor's job.** The supervisor registers the periodic wake-up when starting a run and removes it when the run ends.

The four components are:

1. **Scheduler** — supplies periodic wake-up (heartbeat), triggering the supervisor on a fixed interval. Configured, registered, and removed by the supervisor.
2. **Supervisor** — the sole human-facing interface. It does **no task work itself**; instead, it launches (or attaches to) the external watched session(s), configures the scheduler, watches from outside on each wake-up, reads state and state files, judges progress, reports status to the human, and either intervenes (resume instruction or delegated approval) or hands off to the human.
3. **Orchestrator** *(optional)* — the **parent of parallel workers**. It decomposes work, distributes tasks to workers, and integrates their results (rolling up progress into top-level `progress.md`). When an orchestrator is used, the supervisor watches only the orchestrator from outside to judge, report, and send resume instructions — leaving worker management to the orchestrator.
4. **Worker** — an external, independent session that executes the actual task (a single worker, or multiple workers running in parallel).

Three topologies cover most setups (in all three, the human talks only to the supervisor):

```text
(1) Basic             (2) Direct multi-worker      (3) Orchestrated
  Human                 Human                        Human
    │                     │                            │
    ▼                     ▼                            ▼
Supervisor            Supervisor                   Supervisor
    │                     ├──► Worker 1                │ (watches from outside:
    ▼                     ├──► Worker 2                │  judges, reports, resumes)
  Worker                  └──► Worker N                ▼
                                                   Orchestrator
                                                     (parent of workers:
                                                      distributes & integrates)
                                                       ├──► Worker 1
                                                       └──► Worker N
```

- Use **Basic** for a minimal single-worker task (no orchestrator).
- Use **Direct multi-worker** when the task is already split into independent lanes that only need per-worker progress checks and resume instructions.
- Use **Orchestrated** when work requires ongoing decomposition, task distribution across workers, or result integration — the orchestrator is the parent of the workers, and the supervisor watches only the orchestrator and its top-level `progress.md` from outside.

**State files** hold all durable state: the watched session appends progress to an append-only progress file (`progress.md` — or, when orchestrated, per-worker progress files/lanes with timestamped rollups appended to a top-level `progress.md` by the orchestrator), and the supervisor reads `progress.md` (read-only) and reads/appends one line per wake-up to its own log (`supervisor-log.md`). Because state lives in files rather than the supervisor's memory, a fresh supervisor session can pick up where the previous wake-up left off.

### Stop conditions and per-wake-up reporting

- **Goal and completion criteria**: the human gives the goal and completion criteria to the supervisor, which defines what observable state in `progress.md` and session output counts as `Done` (recorded on line 1 `# meta` of `supervisor-log.md`). As long as the watched session keeps making progress toward the goal, tj-loop continues indefinitely without an arbitrary iteration cap; monitoring stops only on `Done`, when no action can advance the goal (`Needs judgment` / `Unreachable`), or on explicit human abort.
- **Action or stop on no-change**: when the runtime shows the session may still be between steps or activity is ambiguous, report status and allow 1 tick of observation grace (`No change (1/2)`). When a turn has definitively ended short of the goal, when the session is blocked, or on the second consecutive wake-up with no change, the supervisor either takes a concrete action toward the goal (sends one resume instruction with the last state and concrete next step, or grants a delegated approval) or, if it cannot move the task forward, reports to the human and removes the periodic wake-up.
- **Per-wake-up status report**: on every wake-up (including `Progressing` and `No change (1/2)`), the supervisor reports (1) whether the task moved closer to the goal (`delta`), (2) what is blocked or stalled (`blocker`), and (3) what it will do next (`next`). In Separated (UNIX cron) setups where stdout is not visible to the human, write the 3-part report to `supervisor-log.md` and route it to a report file or notification hook. Silent monitoring on no-change is not allowed.

### Inter-session communication and scope

Communication between the supervisor and the watched session (and between an orchestrator and its workers) is **inter-session communication across independent sessions** — primarily through a terminal multiplexer (`tmux`, `Herdr` — a terminal multiplexer for coding agents, `Orca`, etc.), or through a native inter-session channel (Claude Code `SendMessage`, ACP, RPC, or HTTP server API) where the runtime provides one.

**Out of scope — internal subagents**: internal subagents spawned and managed inside a single agent runtime's own tool loop are **not** part of this architecture. tj-loop supervises external, independent sessions across session boundaries so supervision survives stalls, blocks, or context loss inside the watched session.

### Scheduler and periodic wake-up

**Setting up, managing, and removing the periodic wake-up schedule (`cron`, `/loop`, built-in cron, or host timer) is the supervisor's job** — not the human's and not the watched session's. The scheduler and the supervisor do not have to be the same process:

- **Separated** — an external scheduler such as UNIX cron starts a fresh supervisor session on every wake-up (tick) while the worker keeps its single long-running session. State files (`progress.md` / `supervisor-log.md`) carry the supervisor's context across ticks.
- **In-session** — a built-in loop inside the supervisor session, such as Claude Code `/loop` (or similar runtime-native schedulers like OpenCode `/schedule`). Runs only while that session stays alive.
- **Resident agent built-in cron** — a scheduler built into a resident agent (such as Muse — a resident personal agent — or OpenClaw Gateway cron) that wakes the supervisor without losing its session context.
- **Host process timer** — a timer loop in a parent program that hosts a worker child process over RPC or ACP.

When the supervisor's runtime has a built-in scheduler, prefer it over OS cron so the supervisor keeps its session context. The supervisor registers the periodic wake-up when starting a tj-loop run, and removes it when the task finishes (`Done`), is handed off (`Needs judgment` / `Unreachable`), or is aborted.

### Terminology

- **Supervisor** — follows the LangGraph multi-agent supervisor pattern (an agent that reads state and decides whether to resume, approve within delegated permissions, or hand off), rather than a rule-based process restarter such as Erlang/OTP or `supervisord`.
- **Orchestrator** and **Worker** — follow Anthropic's orchestrator-workers pattern and standard process terminology (as in Celery or nginx).
- **Periodic wake-up (heartbeat)** — periodic wake-up is the factual term used throughout; "heartbeat" is noted on first mention because it is commonly used for this concept in agent runtimes and skills.

## Relation to the Ralph loop and `/goal`

- **Ralph loop** ([Geoffrey Huntley](https://ghuntley.com/ralph/)) — tj-loop started as an extension of the Ralph loop. The Ralph loop makes no judgment and restarts the worker in a fresh session on every iteration. tj-loop builds on that by keeping the worker's session and context intact, and adding an external supervisor that judges whether the watched session is `Progressing`, `No change (1/2)` (first ambiguous wake-up with no change — logged and reported with 1-tick observation grace), `Approved` (delegated permission granted), `Holding` / `Released` (direct multi-worker exclusive step), `Stalled` (turn ended short of goal, blocked on non-approval input/error, or second consecutive wake-up with no change), `Done`, `Needs judgment`, or `Unreachable` (never treating an unreachable session as `Done`). When the scheduler and supervisor are separated, the "fresh session per tick + state in files" pattern is applied to the supervisor instead of the worker.
- **`/goal`** — many coding agents provide an in-session `/goal` loop where the same session both performs the task and keeps taking turns inside itself until a goal condition is met. That continuation lives *inside* the session: if the session itself stalls, blocks, or exits, nothing inside it can resume it. In **tj-loop**, **the supervisor itself does no task work**; instead, it watches an **external, independent session** from *outside* via periodic wake-up, communicating across session boundaries via a terminal multiplexer (or a native inter-session channel). Internal subagents spawned inside a single agent runtime are out of scope for tj-loop. tj-loop can be paired with `/goal` on the watched session, and it works equally well when the watched session has no `/goal` at all.

## Examples

### 1. Minimal task (`Basic`: supervisor + 1 worker, no orchestrator)

A single long task with no orchestrator and no terminal multiplexer:

- **Scheduler**: Claude Code `/loop` (every 10 minutes)
- **Supervisor**: Claude Code session
- **Worker**: 1 background Claude Code session (`claude --bg`)
- **State files**: `progress.md` / `supervisor-log.md`

```text
Human (talks only to Supervisor)
  │ gives goal & done criteria
  ▼
Supervisor (Claude Code) ◄── periodic wake-up ──► Scheduler (/loop)
  │  ├── sets up / removes schedule                 (managed by Supervisor)
  │  ├── reads & appends: supervisor-log.md (with 3-part status report)
  │  └── reads: progress.md
  │ starts, checks, resumes (ListAgents / SendMessage — inter-session)
  ▼
Worker (independent Claude Code --bg session)
     └── appends: progress.md
```

### 2. Large-scale task (`Orchestrated`: orchestrator + multiple workers)

A parallelized multi-lane task using a resident supervisor, an orchestrator (parent of the workers), and parallel workers:

- **Scheduler**: Muse built-in cron (every 15 minutes, configured and removed by Muse)
- **Supervisor**: Muse (sole human-facing interface; watches from outside)
- **Orchestrator**: Claude Code (parent of the workers; distributes tasks and integrates results)
- **Workers**: Codex (× N, independent sessions)
- **Multiplexer**: Herdr (a terminal multiplexer for coding agents — inter-session communication)
- **State files**: top-level `progress.md` / per-worker progress files / `supervisor-log.md`

```text
Human (talks only to Supervisor)
  │ conversation (goal & done criteria; receives reports & handoffs)
  ▼
Supervisor (Muse) ◄── periodic wake-up ──► Scheduler (Muse built-in cron)
  │  ├── sets up / removes schedule          (managed by Supervisor)
  │  ├── reads & appends: supervisor-log.md (with 3-part status report)
  │  └── reads: top-level progress.md
  │ starts, checks, resumes from outside (via Herdr)
  ▼
Orchestrator (Claude Code — parent of workers)
  │  └── appends rollups: top-level progress.md
  │ distributes tasks & integrates results (via Herdr)
  ▼
Workers (Codex) × N (independent sessions)
     └── append: per-worker progress files (or lanes)
```

## Minimal requirements

1. The human gives the goal and completion criteria to the supervisor; the supervisor itself does no task work and watches an external, independent session (worker or orchestrator) from outside.
2. The supervisor configures and removes its own periodic wake-up schedule — an in-session loop (such as Claude Code `/loop`), a resident agent's built-in cron, an external scheduler such as UNIX cron, or a host process timer.
3. The supervisor can read the watched session's state, output (via a terminal multiplexer or native inter-session channel — not internal subagents), and state files (`progress.md` / `supervisor-log.md`), and emit a 3-part status report on every wake-up.
4. The supervisor can deliver a resume instruction (or delegated approval) across the session boundary — or report to the human and remove the wake-up when it cannot advance the task.

Everything else (dashboards, scoring gates, custom notifications) is an implementation detail of a particular setup.

## For agents

The instructions a supervisor session follows live in the tj-loop skill: [tj-loop/SKILL.md](tj-loop/SKILL.md) holds the common rules, and the per-environment adapters live in the `tj-loop/adapters/` subdirectory. To install from the repository root, copy the inner `tj-loop/` directory into your skills directory (for Claude Code: `mkdir -p ~/.claude/skills && cp -r ./tj-loop ~/.claude/skills/`, resulting in `~/.claude/skills/tj-loop/SKILL.md`).

## References

- [codex-whip](https://github.com/agticorp/codex-whip) by agticorp — the closest prior work we found in a survey on 2026-11-19: a manager LLM, woken periodically, reads a Codex session's state via tmux and injects continuations.
- [Ralph loop](https://ghuntley.com/ralph/) by Geoffrey Huntley — the starting point this pattern builds on.
- [Building Effective Agents](https://www.anthropic.com/engineering/building-effective-agents) by Anthropic — source of the orchestrator-workers pattern terminology.
- [LangGraph Supervisor](https://github.com/langchain-ai/langgraph-supervisor-py) — prior art for the supervisor agent terminology.
- [Claude Code Scheduled Tasks (`/loop`)](https://code.claude.com/docs/en/scheduled-tasks) — in-session periodic wake-up documentation.
- [OpenClaw Cron Jobs](https://docs.claw.so/engine/automation/cron-jobs/) — resident-agent Gateway cron documentation.
