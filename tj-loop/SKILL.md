---
name: tj-loop
version: 1.1.0
description: Keep a long autonomous task going by pairing a supervisor with a watched session — a single worker, multiple workers directly, or an orchestrator driving parallel workers. The supervisor wakes up periodically, reads state and state files, judges progress, and sends a resume instruction when stalled. Works with Claude Code, Codex, OpenCode, Pi, Antigravity, and Muse through the adapter files in the adapters/ subdirectory.
---

# tj-loop — Session Supervisor

## Roles

- **Worker session**: runs the task.
- **Supervisor session**: checks the watched session's state on a fixed interval, judges progress, and intervenes only when needed.
- **Orchestrator session** *(optional)*: sits between the supervisor and parallel workers; breaks work down and drives the workers.
- Choosing between direct multi-worker and an orchestrator: watch multiple workers directly when the task is already split into independent lanes that only need per-worker progress checks and resume instructions (see "One supervisor, several workers"). Place an orchestrator in between when work requires ongoing decomposition, coordination across workers, or result integration (see "Supervisor, orchestrator, and workers").

## Common rules (all environments)

In the rules below, **watched session** refers to the worker, or to the orchestrator when an orchestrator sits between the supervisor and parallel workers.

- **State files**: durable state lives in files, not in the supervisor's memory. The watched session appends progress to a named append-only progress file (e.g. `progress.md`); the supervisor reads and appends one line per judgment or intervention to its own log (e.g. `supervisor-log.md`). A fresh supervisor session can pick up where the last wake-up left off.
- **Log header and entry format**:
  - Line 1 of `supervisor-log.md` is a fixed metadata header recording the wake-up job ID/name (if any), watched session/pane identifier(s), and progress file path(s), so completion or handoff can always retrieve the job ID from line 1 even after many log entries or context compaction.
  - Every subsequent line records one wake-up judgment: timestamp, watched session name, judgment, observed `progress.md` tail marker (line count and/or last heading/summary), and action taken. Example:
    ```text
    # meta | wake-up: <job-id-or-cron> | target: worker-a | progress: progress.md
    2026-11-19T14:00Z | worker-a | Progressing | progress.md L42 "tests passing" | none
    ```
- **Progress file setup**: when launching a watched session, put the progress file in the task text — its path, the instruction to append timestamped progress as work advances, and the instruction to append a brief "starting `<command>`" line right before any long-running build or test command. When attaching to an **already-running session**, check first whether `progress.md` exists and is being updated; if not, send the progress file path and append instruction to the watched session before registering the periodic wake-up.
- **Periodic wake-up (heartbeat)**: the supervisor wakes up on a fixed interval — set longer than a typical single tool call. The periodic wake-up is the supervisor's own business: an in-session loop, a resident agent's built-in cron, an external scheduler such as UNIX cron, or a host process timer. When the supervisor's runtime provides a built-in scheduler, prefer it over OS cron so the supervisor keeps its session context. The watched session does not need its own continuation feature (such as `/goal`): continuation is supplied from outside.
- **Wake-up lifecycle**: register the periodic wake-up when starting a tj-loop run, and remove (deregister) it when the run finishes or is handed off (for multiple workers sharing one wake-up, see "One supervisor, several workers" below). Do not rely on manual checks.
- **Per-wake-up judgment**: on each wake-up, read the watched session's runtime state, the tail of `progress.md`, and the last two log entries for that session in `supervisor-log.md` (previous judgments, last observed progress marker, and whether a resume was already sent for the current stall). **Always append one line to `supervisor-log.md` for every judgment**, evaluating in the following order:
  - **Unreachable** (state cannot be read — the watched session is gone or unreachable): do not treat it as `Done`. Log `Unreachable`, leave any surviving session untouched, and hand it to the human (follow "Stopping and handoff").
  - **Done** (`progress.md` and recent output confirm the task is complete): log `Done`, summarize the result for the human, and follow "Stopping and handoff" (remove the periodic wake-up for a single watched session).
  - **Needs judgment** (any of: waiting for approval on an action outside permissions explicitly delegated to the supervisor by the human, or when unsure — **never auto-approve outside delegated permissions, even on the first occurrence**; work outside the watched session's permissions; the session declines an instruction; or the immediately preceding log entry was `Stalled` (`resume sent`) at the same `progress.md` marker and the session is still blocked or still idle with no progress change): log `Needs judgment`, stop intervening, **leave the watched session running**, and hand it to the human (follow "Stopping and handoff").
  - **Progressing** (first baseline check when not blocked; or `progress.md` moved since the last wake-up; or the runtime clearly shows an active, non-blocked tool call such as `busy` / `isStreaming` with advancing output): log `Progressing` to `supervisor-log.md`; do not intervene and wait for the next wake-up.
  - **No change (1/2)** (not blocked, not clearly advancing an active tool call, `progress.md` has not moved since the immediately preceding wake-up, and the prior log entry was neither `No change (1/2)` nor `Stalled` (`resume sent`) at the same marker): log `No change (1/2)` with the unchanged marker; do not intervene yet and wait for the next wake-up.
  - **Stalled** (not already `Stalled` (`resume sent`) at the same marker, and either: blocked — waiting for input, stopped on an error, or waiting for an approval that falls within permissions explicitly delegated to the supervisor — OR a second consecutive wake-up with no progress change after `No change (1/2)`): send one resume instruction attaching the last state from `progress.md`, and log `Stalled` + `resume sent`.
- **One resume per stall**: never resend a resume instruction for the same stall. If the session has not moved past that `progress.md` marker by the next wake-up after `resume sent`, escalate to `Needs judgment` and hand it to the human.
- **Delivering instructions to TUI panes**: how to deliver an instruction depends on how the watched session is waiting. A session at a plain prompt takes plain text; a session showing an approval or selection menu needs the supervisor to read the pane first. Because TUI key input cannot be declined by the watched session, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor**; otherwise do not approve — escalate immediately to `Needs judgment`. Always confirm the input line is empty before sending (leftover text mixes with what you send) and match the session's waiting shape.
- **Handoff**: handing to the human means reporting in the supervisor session's own output and recording the handoff in `supervisor-log.md`.

## One supervisor, several workers

One supervisor can watch several workers directly.

- The common rules apply to each worker separately. Each worker has its own progress file; the supervisor judges each one on its own, and a resume goes to the worker that stalled, not to all of them.
- **Tracking active vs terminal workers**: on each wake-up, read `# meta` (line 1 of `supervisor-log.md`) for the full worker list and check each worker's **latest entry** in `supervisor-log.md`. If a worker's latest entry is already terminal (`Done`, `Needs judgment`, or `Unreachable`), **skip it** on subsequent wake-ups (do not re-check, re-log, or re-report).
- On each wake-up, read every remaining active worker's state. When the workers run at the same pace, one check can cover them all; when they run at different paces, check each on its own.
- **Shared exclusive step (`Holding`)**: if workers share a step that cannot run twice at once (e.g. a tool that accepts one run at a time), queue the workers and tell waiting workers to hold until their turn. Log a waiting worker as `Holding (waiting on <worker/resource>)` in `supervisor-log.md` and exclude it from `Stalled` judgment while held. On the wake-up where the active worker clears that step, send one release/resume instruction to the next queued worker (this release does not count as a stall retry). If coordination goes beyond simple single-step queuing, use an Orchestrator instead.
- `supervisor-log.md` records one line per judgment or intervention and names the worker in each line.
- **Shared wake-up removal**: when a single worker reaches a terminal state (`Done`, `Needs judgment`, or `Unreachable`), stop monitoring only that worker (stopping its process only if `Done` and supervisor-spawned headless/background). **Remove the shared periodic wake-up only when every worker listed in `# meta` has a terminal latest entry in `supervisor-log.md`**, or on explicit abort.

## Supervisor, orchestrator, and workers

When work is parallelized behind an orchestrator, the supervisor watches the orchestrator rather than individual workers.

- **Progress files (append-only)**: each worker writes progress to its own file (or updates its lane), and the orchestrator **appends** timestamped rollup entries to the top-level `progress.md` that the supervisor reads (do not rely on in-place table edits alone, which leave tail/line-count markers unchanged). Include this layout in the orchestrator's launch instructions.
- **Resume instructions**: apply the common stall rules to the orchestrator. When top-level `progress.md` does not move across two consecutive wake-ups (after `No change (1/2)`), or the orchestrator is blocked (within delegated permissions), send one resume instruction to the orchestrator with the last recorded state from `progress.md`. Do not send resume instructions directly to individual workers — the orchestrator is responsible for checking and resuming its workers.
- **Handoff and stopping**: if the orchestrator is `Needs judgment` or `Unreachable`, remove the periodic wake-up, **leave the orchestrator and workers running**, and hand off to the human. On explicit abort or teardown, remove the periodic wake-up first, then stop the orchestrator (and any workers still running).

## Adapters

Only the mechanics differ per environment: how the supervisor reads state, how it delivers an instruction, and where the periodic wake-up lives. Before starting, read the adapter for the watched session's (and, if applicable, supervisor's) environment in `adapters/`:

- Claude Code — `adapters/claude-code.md` (native session messaging, or a terminal route: tmux, Herdr, Orca, etc.)
- Codex — `adapters/codex.md` (app-server, or a terminal route: tmux, Herdr, Orca, etc.)
- OpenCode — `adapters/opencode.md` (server API)
- Pi — `adapters/pi.md` (RPC, or an interactive session via a terminal route / helper extension)
- Antigravity (agy) — `adapters/antigravity.md` (ACP, or a terminal route: tmux, Herdr, Orca, etc.)
- Muse (supervisor) — `adapters/muse.md` (built-in cron as periodic wake-up)

## Stopping and handoff

Separate **removing the periodic wake-up** from **stopping the watched session** (read line 1 of `supervisor-log.md` if needed to retrieve the wake-up job ID):

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up (or, in direct multi-worker mode, skip this worker on future wake-ups and remove the shared wake-up only when all workers in `# meta` are terminal). **Do not stop** the watched session — leave its live context intact for the human to inspect or take over. (For headless stdio adapters where a human cannot attach directly, follow the adapter's handoff procedure.)
- **Completion (`Done`)**: remove the periodic wake-up (once all watched workers in `# meta` are terminal). If the supervisor spawned a dedicated background/headless process (such as `claude --bg`, `agy acp`, or `pi --mode rpc`), stop it per the adapter; if the watched session is an interactive TUI pane started by the human, leave it in place.
- **Explicit abort / teardown** (human cancels the run): remove the periodic wake-up first, then stop the watched session (and any remaining workers) following the adapter's specifics.
