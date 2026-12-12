---
name: tj-loop
version: 1.1.0
description: Run a long task as a pair of sessions — a worker and a supervisor. The supervisor wakes up periodically, reads the worker's state, judges progress, and sends a resume instruction when the worker stalls. Works with Claude Code natively, and with Codex, OpenCode, Pi, Antigravity, and Muse through the adapter files in this directory. Use when a long autonomous run needs to be kept going.
---

# tj-loop — Session Supervisor

## Roles

- **Worker session**: runs the task.
- **Supervisor session**: checks the watched session's state on a fixed interval, judges progress, and intervenes only when needed.
- **Orchestrator session** *(optional)*: sits between the supervisor and parallel workers; breaks work down and drives the workers.
- One supervisor can watch several workers directly (see "One supervisor, several workers" below) or watch an orchestrator that drives the workers (see "Supervisor, orchestrator, and workers" below).

## Common rules (all environments)

- State lives in files, not in the supervisor's memory. The worker appends progress to a named file (e.g. `progress.md`); the supervisor appends one line per judgment or intervention to its own log (e.g. `supervisor-log.md`). A supervisor run can start fresh and still pick up where the last one left off.
- When launching the worker, put the progress file in the task text: its path, and the instruction to append progress as the work goes. The judgments below depend on that file moving.
- The supervisor wakes up on a fixed interval — its periodic wake-up (heartbeat). The periodic wake-up is the supervisor's own business: an in-session loop, a resident agent's built-in cron, an external scheduler such as UNIX cron, or a host process timer. When the supervisor's runtime provides a built-in scheduler, prefer it over OS cron so the supervisor keeps its session context. The worker's environment does not need its own continuation feature (some environments have one, such as `/goal`): continuation is supplied from outside.
- Register the periodic wake-up when starting a tj-loop run, and remove (deregister) it when the task is Done or handed off to the human. Do not rely on manual checks.
- On each wake-up, the supervisor reads the worker's state, the tail of the progress file, and the tail of its own log (its last judgment, and whether it already intervened in this stall), then judges:
  - Progressing (working, and the progress file is moving): do nothing.
  - Stalled (no progress change across two consecutive wake-ups, or blocked — waiting for approval, waiting for input, or stopped on an error): send a resume instruction, attaching the last state from the progress file.
  - Done: summarize the result for the human, remove the periodic wake-up, and stop.
  - Needs judgment (work outside the worker's permissions; the worker will not proceed, including declining an instruction in environments where instructions arrive as requests; the same stall repeats after a resume): stop intervening, remove the periodic wake-up, and hand it to the human.
  - State cannot be read (the worker session is gone or unreachable): do not treat it as Done. Remove the periodic wake-up and hand it to the human.
- One resume instruction per stall. Never resend for the same stall. If a resume does not move it, hand it to the human.
- Handing to the human means: report in the supervisor session's own output, and record the handoff in the supervisor log.

## One supervisor, several workers

One supervisor can watch several workers.

- The common rules apply to each worker separately. Each worker has its own progress file; the supervisor judges each one on its own, and a resume goes to the worker that stalled, not to all of them.
- On each wake-up, read every worker's state. When the workers run at the same pace, one check can cover them all; when they run at different paces, check each on its own.
- How to deliver a result depends on how the worker is waiting. A worker that polls on a timer takes plain text. A worker showing a menu needs the supervisor to read the pane first, pick the menu item, then send the details. Read the pane before sending: the form of the reply must match the worker's waiting shape.
- A step the workers share that cannot run twice at once (for example a tool that accepts one run at a time) makes the workers run one after another at that step. Do not work around the tool's own rule: queue the workers instead, and tell the waiting worker to hold until its turn.
- The supervisor log records one line per judgment or intervention, and names the worker in each line.
- Stopping: remove the periodic wake-up first, then stop each worker that is still running.

## Supervisor, orchestrator, and workers

When work is parallelized behind an orchestrator, the supervisor watches the orchestrator rather than individual workers.

- **Progress files**: each worker writes progress to its own file (or updates its lane in a shared progress file), and the orchestrator maintains the top-level progress file (`progress.md`) that the supervisor reads. Include this layout in the orchestrator's launch instructions.
- **Resume instructions**: apply the common stall rules to the orchestrator. When the top-level progress file does not move across two consecutive wake-ups, or the orchestrator is blocked, send one resume instruction to the orchestrator with the last recorded state from `progress.md`. Do not send resume instructions directly to individual workers — the orchestrator is responsible for checking and resuming its workers.
- **Handoff and stopping**: if the orchestrator cannot proceed or repeats the same stall after a resume, remove the periodic wake-up and hand it to the human. On stop, remove the periodic wake-up first, then stop the orchestrator (and any workers still running).

## Adapters

Only the mechanics differ per environment: how the supervisor reads state, how it delivers an instruction, and where the periodic wake-up lives. Before starting, read the adapter for the worker's (and, if applicable, supervisor's) environment:

- Claude Code — `adapters/claude-code.md` (native session messaging)
- Codex — `adapters/codex.md` (app-server, or a terminal route: tmux, Herdr, Orca, etc.)
- OpenCode — `adapters/opencode.md` (server API)
- Pi — `adapters/pi.md` (RPC)
- Antigravity (agy) — `adapters/antigravity.md` (ACP, or a terminal route: tmux, Herdr, Orca, etc.)
- Muse (supervisor) — `adapters/muse.md` (built-in cron as periodic wake-up)

## Stopping

- Remove (stop) the periodic wake-up first, then stop the watched session (worker or orchestrator) if it is still running. Each adapter gives the environment's specifics.
