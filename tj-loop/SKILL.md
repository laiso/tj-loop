---
name: tj-loop
version: 1.1.0
description: Keep a long autonomous task going by pairing a supervisor with a watched session — a single worker, multiple workers directly, or an orchestrator driving parallel workers. The supervisor wakes up periodically, reads state and state files, judges progress, and sends a resume instruction when stalled. Works with Claude Code natively, and with Codex, OpenCode, Pi, Antigravity, and Muse through the adapter files in this directory.
---

# tj-loop — Session Supervisor

## Roles

- **Worker session**: runs the task.
- **Supervisor session**: checks the watched session's state on a fixed interval, judges progress, and intervenes only when needed.
- **Orchestrator session** *(optional)*: sits between the supervisor and parallel workers; breaks work down and drives the workers.
- Choosing between direct multi-worker and an orchestrator: watch multiple workers directly when the task is already split into independent lanes that only need per-worker progress checks and resume instructions (see "One supervisor, several workers"). Place an orchestrator in between when work requires ongoing decomposition, coordination across workers, or result integration (see "Supervisor, orchestrator, and workers").

## Common rules (all environments)

In the rules below, **watched session** refers to the worker, or to the orchestrator when an orchestrator sits between the supervisor and parallel workers.

- **State files**: durable state lives in files, not in the supervisor's memory. The watched session appends progress to a named progress file (e.g. `progress.md`); the supervisor reads and appends one line per judgment or intervention to its own log (e.g. `supervisor-log.md`). A fresh supervisor session can pick up where the last wake-up left off.
- **Log entry format**: each line in `supervisor-log.md` must record the timestamp, watched session name, judgment, the observed tail marker of `progress.md` (e.g. line count or last heading/summary), and the action taken — enough for a stateless supervisor on the next wake-up to tell whether `progress.md` moved and whether a resume was already sent for this stall. Example:
  `2026-11-19T14:00Z | worker-a | Progressing | progress.md L42 "tests passing" | none`
- **Progress file setup**: when launching a watched session, put the progress file in the task text — its path, and the instruction to append progress as the work goes. When attaching to an **already-running session**, check first whether `progress.md` exists and is being updated; if not, send the progress file path and append instruction to the watched session before registering the periodic wake-up. The judgments below depend on that file moving.
- **Periodic wake-up (heartbeat)**: the supervisor wakes up on a fixed interval. The periodic wake-up is the supervisor's own business: an in-session loop, a resident agent's built-in cron, an external scheduler such as UNIX cron, or a host process timer. When the supervisor's runtime provides a built-in scheduler, prefer it over OS cron so the supervisor keeps its session context. The watched session does not need its own continuation feature (such as `/goal`): continuation is supplied from outside.
- **Wake-up lifecycle**: register the periodic wake-up when starting a tj-loop run, and remove (deregister) it when the task is `Done`, `Needs judgment`, or `Unreachable`. Do not rely on manual checks.
- **Per-wake-up judgment**: on each wake-up, the supervisor reads the watched session's state, the tail of `progress.md`, and the tail of `supervisor-log.md` (its last judgment, the last observed progress marker, and whether it already intervened in this stall), then judges:
  - **Progressing** (working, and `progress.md` is moving): do nothing; wait for the next wake-up.
  - **Stalled** (no progress change across two consecutive wake-ups, or blocked — waiting for approval, waiting for input, or stopped on an error): send one resume instruction, attaching the last state from `progress.md`.
  - **Done**: summarize the result for the human, remove the periodic wake-up, and stop (see "Stopping and handoff").
  - **Needs judgment** (work outside the watched session's permissions; the session will not proceed, including declining an instruction in environments where instructions arrive as requests; the same stall repeats after a resume): stop intervening, remove the periodic wake-up, **leave the watched session running**, and hand it to the human.
  - **Unreachable (state cannot be read)** (the watched session is gone or unreachable): do not treat it as `Done`. Remove the periodic wake-up, leave any surviving session untouched, and hand it to the human.
- **One resume per stall**: never resend a resume instruction for the same stall. If a resume does not move the watched session, hand it to the human.
- **Delivering instructions to TUI panes**: how to deliver an instruction depends on how the watched session is waiting. A session at a plain prompt takes plain text; a session showing an approval or selection menu needs the supervisor to read the pane first, pick the menu item, then send any details. Always read the pane before sending: confirm the input line is empty (leftover text mixes with what you send) and match the session's waiting shape.
- **Handoff**: handing to the human means reporting in the supervisor session's own output and recording the handoff in `supervisor-log.md`.

## One supervisor, several workers

One supervisor can watch several workers directly.

- The common rules apply to each worker separately. Each worker has its own progress file; the supervisor judges each one on its own, and a resume goes to the worker that stalled, not to all of them.
- On each wake-up, read every worker's state. When the workers run at the same pace, one check can cover them all; when they run at different paces, check each on its own.
- A step the workers share that cannot run twice at once (for example a tool that accepts one run at a time) makes the workers run one after another at that step. Do not work around the tool's own rule: queue the workers instead, and tell the waiting worker to hold until its turn.
- `supervisor-log.md` records one line per judgment or intervention and names the worker in each line.
- Stopping: follow "Stopping and handoff" below (remove the periodic wake-up first before stopping any running workers).

## Supervisor, orchestrator, and workers

When work is parallelized behind an orchestrator, the supervisor watches the orchestrator rather than individual workers.

- **Progress files**: each worker writes progress to its own file (or updates its lane in a shared progress file), and the orchestrator maintains the top-level `progress.md` that the supervisor reads. Include this layout in the orchestrator's launch instructions.
- **Resume instructions**: apply the common stall rules to the orchestrator. When top-level `progress.md` does not move across two consecutive wake-ups, or the orchestrator is blocked, send one resume instruction to the orchestrator with the last recorded state from `progress.md`. Do not send resume instructions directly to individual workers — the orchestrator is responsible for checking and resuming its workers.
- **Handoff and stopping**: if the orchestrator is `Needs judgment` or `Unreachable`, remove the periodic wake-up, **leave the orchestrator and workers running**, and hand off to the human. On explicit abort or teardown, remove the periodic wake-up first, then stop the orchestrator (and any workers still running).

## Adapters

Only the mechanics differ per environment: how the supervisor reads state, how it delivers an instruction, and where the periodic wake-up lives. Before starting, read the adapter for the watched session's (and, if applicable, supervisor's) environment:

- Claude Code — `adapters/claude-code.md` (native session messaging, or a terminal route: tmux, Herdr, Orca, etc.)
- Codex — `adapters/codex.md` (app-server, or a terminal route: tmux, Herdr, Orca, etc.)
- OpenCode — `adapters/opencode.md` (server API)
- Pi — `adapters/pi.md` (RPC)
- Antigravity (agy) — `adapters/antigravity.md` (ACP, or a terminal route: tmux, Herdr, Orca, etc.)
- Muse (supervisor) — `adapters/muse.md` (built-in cron as periodic wake-up)

## Stopping and handoff

Separate **removing the periodic wake-up** from **stopping the watched session**:

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up only. **Do not stop** the watched session — leave its live context intact for the human to inspect or take over.
- **Completion (`Done`)**: remove the periodic wake-up. If the supervisor spawned a dedicated background/headless process (such as `claude --bg`, `agy acp`, or `pi --mode rpc`), stop it per the adapter; if the watched session is an interactive TUI pane started by the human, leave it in place.
- **Explicit abort / teardown** (human cancels the run): remove the periodic wake-up first, then stop the watched session (and any remaining workers) following the adapter's specifics.
