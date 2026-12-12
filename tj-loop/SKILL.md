---
name: tj-loop
version: 1.1.0
description: Keep a long autonomous task going by pairing a supervisor with a watched session — a single worker, multiple workers directly, or an orchestrator driving parallel workers. The supervisor wakes up periodically, runs a deterministic state script for tick/cap/transition tracking, reads state and state files, reports status, and sends a resume instruction when stalled. Works with Claude Code, Codex, OpenCode, Pi, Antigravity, and Muse through the adapter files in the adapters/ subdirectory.
---

# tj-loop — Session Supervisor

## Roles

- **Worker session**: runs the task.
- **Supervisor session**: checks the watched session's state on a fixed interval, runs `scripts/tj-loop-state.py` for deterministic tick/cap/transition tracking, reports status, and intervenes only when needed.
- **Orchestrator session** *(optional)*: sits between the supervisor and parallel workers; breaks work down and drives the workers.
- Choosing between `Basic` (1 worker), `Direct multi-worker`, and `Orchestrated`: use `Basic` for a single self-contained task; watch multiple workers directly when the task is already split into independent lanes that only need per-worker progress checks and resume instructions (see "Direct multi-worker"); place an orchestrator in between when work requires ongoing decomposition, coordination across workers, or result integration (see "Orchestrated").

## Common rules (all environments)

In the rules below, **watched session** refers to the worker, or to the orchestrator when an orchestrator sits between the supervisor and parallel workers.

- **Goal, stop conditions, and iteration cap**: before starting a tj-loop run, define three bounds on the supervisor side and record them via `scripts/tj-loop-state.py init`:
  1. **Goal and completion criteria**: what observable state in `progress.md` and the session output (plus optional `--verify-cmd` exit code 0) counts as `Done`.
  2. **Wake-up interval**: fixed interval longer than a typical single tool call.
  3. **Maximum wake-ups (`max_wakeups`)**: hard upper bound on supervision ticks owned by the supervisor so a run never loops indefinitely. If `max_wakeups` is reached without completion, report status to the human, remove the periodic wake-up, and hand off (`Needs judgment`).
- **Deterministic state script (`scripts/tj-loop-state.py`)**: separate **semantic judgment** (done by the LLM: checking whether the goal criteria are truly met, reading runtime output/blockers, drafting the concrete resume instruction and 3-part report) from **deterministic state transitions** (done by `scripts/tj-loop-state.py`, zero external dependencies, Python 3.9+):
  - **On start**: initialize a fresh `supervisor-state.json` and `supervisor-log.md` (use run-specific paths for concurrent or repeated runs) so prior `Done` entries never trigger false completion or immediate skip:
    ```bash
    python3 scripts/tj-loop-state.py init \
      --state-file supervisor-state.json --log-file supervisor-log.md \
      --wakeup-id <job-id-or-cron> --goal "<done criteria>" --max-wakeups 20 \
      --target worker-a=progress.md
    ```
  - **On each wake-up**: inspect the watched session's runtime state and `progress.md`, then run `scripts/tj-loop-state.py tick` — it atomically increments `tick`, fingerprints `progress.md` (bytes, lines, SHA-256), enforces `max_wakeups` and `One resume per stall`, computes `all_terminal` and `remove_wakeup`, and appends the 3-part status line to `supervisor-log.md`:
    ```bash
    python3 scripts/tj-loop-state.py tick \
      --state-file supervisor-state.json --log-file supervisor-log.md \
      --target worker-a --runtime <active|idle|blocked_input|blocked_error|delegated_approval|outside_approval|declined|non_empty_input|done|unreachable> \
      --delta "<what changed>" --blocker "<blocker or none>" --next-step "<action>"
    ```
- **State files**: durable state lives in files, not in the supervisor's memory. The watched session appends progress to a named append-only progress file (e.g. `progress.md`); the supervisor reads `progress.md` (read-only) and updates `supervisor-state.json` and `supervisor-log.md` via `scripts/tj-loop-state.py`.
- **Log header and entry format (`supervisor-log.md`)**:
  - Line 1 is a fixed `# meta` header with a unified `targets:` schema (`NAME=PROGRESS_PATH`, comma-separated for multiple workers).
  - Every subsequent line records one wake-up judgment including the 3-part summary (`delta` / `blocker` / `next`).
  - Single watched session example:
    ```text
    # meta | wake-up: <job-id-or-cron> | goal: <done criteria> | max_wakeups: 20 | targets: worker-a=progress.md
    2026-11-19T14:00Z | 1/20 | worker-a | Progressing | progress.md L42:1840B:a1b2c3d4e5f60718 | delta: unit tests added | blocker: none | next: check on next wake-up
    ```
  - Direct multi-worker example (same `tick/max` using `--same-tick` for the 2nd+ worker):
    ```text
    # meta | wake-up: <job-id-or-cron> | goal: <done criteria> | max_wakeups: 20 | targets: worker-a=progress-a.md, worker-b=progress-b.md
    2026-11-19T14:00Z | 1/20 | worker-a | Progressing | progress-a.md L18:720B:1122334455667788 | delta: lint fixed | blocker: none | next: check on next wake-up
    2026-11-19T14:00Z | 1/20 | worker-b | Holding | progress-b.md L9:310B:99aabbccddeeff00 | delta: waiting on worker-a | blocker: waiting on worker-a | next: release when worker-a clears step
    ```
- **Periodic wake-up (heartbeat)**: the supervisor wakes up on a fixed interval. The periodic wake-up is the supervisor's own business: an in-session loop, a resident agent's built-in cron, an external scheduler such as UNIX cron, or a host process timer. When the supervisor's runtime provides a built-in scheduler, prefer it over OS cron so the supervisor keeps its session context. The watched session does not need its own continuation feature (such as `/goal`): continuation is supplied from outside.
- **Progress file setup**: when launching a watched session, put the progress file in the task text — its path, the instruction to append timestamped progress as work advances, and the instruction to append a brief "starting `<command>`" line right before any long-running build or test command. When attaching to an **already-running session**, check first whether `progress.md` exists and is being updated; if not, send the progress file path and append instruction to the watched session before registering the periodic wake-up.
- **Wake-up lifecycle**: register the periodic wake-up when starting a tj-loop run, and remove (deregister) it when `scripts/tj-loop-state.py tick` returns `"remove_wakeup": true` (all targets in `# meta` are terminal) or on explicit abort. Do not rely on manual checks.
- **Per-wake-up status report (no silent monitoring)**: on **every** wake-up — including `Progressing` and `No change (1/2)` — emit a 3-part status report:
  1. **Closer to goal? (`delta`)** — what changed in `progress.md` / runtime output since the last wake-up (or explicitly "no change").
  2. **Blocked or stalled? (`blocker`)** — what is blocking progress, if anything.
  3. **Next action (`next`)** — what concrete step the supervisor is taking now (or what it will check next).
  In interactive or resident supervisors (Claude Code `/loop`, Muse), output this directly in the supervisor conversation in addition to `supervisor-log.md`. In **Separated (UNIX cron)** setups where stdout is not visible to the human, pass `--report-file <path>` (or pipe `supervisor-log.md` / the script JSON output to a notification hook) so every wake-up report and handoff reaches the human. Silent monitoring when nothing changes is not allowed.
- **Action or stop on no-change**: on the first unblocked wake-up with no progress change (`No change (1/2)`), report status and allow **1 tick of observation grace**. On the second consecutive wake-up with no change — or immediately when blocked — the supervisor must either take a concrete action toward the goal (send one resume instruction with the last state and concrete next step, or grant a delegated approval) — or, if it cannot move the task closer to the goal (already resumed at this marker, blocked outside delegated permissions, non-empty TUI input line, or `max_wakeups` reached), **report to the human and remove the periodic wake-up**.
- **Per-wake-up judgment order** (enforced deterministically by `scripts/tj-loop-state.py tick`):
  1. **Unreachable** (state cannot be read — the watched session is gone or unreachable): do not treat it as `Done`. Log `Unreachable`, report to the human, leave any surviving session untouched, and follow "Stopping and handoff".
  2. **Done** (`progress.md` and recent output — plus optional `--verify-cmd` — confirm the goal's completion criteria are met): log `Done`, summarize the result for the human, and follow "Stopping and handoff".
  3. **`max_wakeups` cap reached** (`tick >= max_wakeups` without completion — evaluated **before** `Holding / Released` and `Approved` so the hard cap can never be bypassed): log `Needs judgment`, report to the human, leave the watched session running, and follow "Stopping and handoff".
  4. **Holding / Released** *(direct multi-worker exclusive step only)*: if the predecessor holding the exclusive step has terminated without `Done` (`Needs judgment` or `Unreachable`), immediately exit `Holding` into **`Needs judgment`** (preventing an infinite hold loop). Otherwise, if the active worker has not cleared the step, log `Holding (waiting on <worker/resource>)` and wait; if it just cleared the step, send one release instruction and log `Released` (`release sent`).
  5. **Approved** (waiting on an approval prompt whose requested action falls within permissions explicitly delegated to the supervisor by the human, and this exact approval key has not already been granted at the current `progress.md` fingerprint): respond via the adapter's approval mechanism (TUI menu selection or JSON-RPC permission response — not a free-text resume prompt) and log `Approved`.
  6. **Needs judgment** (any of: waiting for approval outside permissions explicitly delegated to the supervisor, or when unsure — **never auto-approve outside delegated permissions, even on the first occurrence**; the same delegated approval key repeats at the current fingerprint; work outside the watched session's permissions; the session declines an instruction; a TUI pane's input line is non-empty; or a `Stalled` (`resume sent`) entry already exists at the current fingerprint and the session is now blocked or idle — i.e., not actively advancing a non-blocked tool call): log `Needs judgment`, stop intervening, **leave the watched session running**, report to the human, and follow "Stopping and handoff".
  7. **Progressing** (**not blocked**, and any of: first baseline check; `progress.md` fingerprint changed since the last wake-up; or the runtime clearly shows an active, non-blocked tool call such as `busy` / `isStreaming` with advancing output): log `Progressing`, emit the 3-part status report, and wait for the next wake-up.
  8. **No change (1/2)** (not blocked, not clearly advancing an active tool call, `progress.md` fingerprint unchanged, no `Stalled` (`resume sent`) at the current fingerprint, and the immediately preceding entry for this session was **not** `No change (1/2)`): log `No change (1/2)`, emit the 3-part status report, and wait 1 tick.
  9. **Stalled** (no `Stalled` (`resume sent`) at the current fingerprint, and either: blocked — waiting for non-approval input or stopped on an error — OR the immediately preceding entry for this session was `No change (1/2)` at the same fingerprint and `progress.md` still has not moved): send one resume instruction attaching the last state from `progress.md` and concrete next step toward the goal, and log `Stalled` (`resume sent`).
- **One resume per stall**: never resend a resume instruction for the same `progress.md` fingerprint. If the session is blocked or idle at that same fingerprint on any subsequent wake-up after `resume sent` (i.e., not actively advancing a non-blocked tool call or waiting on a new delegated approval), escalate to `Needs judgment`, report to the human, and remove the periodic wake-up.
- **Delivering instructions to TUI panes**: how to deliver an instruction depends on how the watched session is waiting. Always read the pane before sending:
  - **Non-empty input line**: if the pane's input line is not empty (e.g. the human is typing or leftover text sits in the prompt), **do not clear it (`Ctrl-U`) and do not send text** — pass `--runtime non_empty_input` (`Needs judgment`) and hand off to the human so human input is never overwritten.
  - **Approval or selection menu**: because TUI key input cannot be declined by the watched session, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor** (`Approved`); otherwise do not approve — escalate immediately to `Needs judgment`.
  - **Plain prompt**: send plain text followed by Enter as a separate key.
- **Handoff**: handing to the human means reporting the 3-part status and handoff reason in the supervisor session's own output (or configured report file / notification hook for Separated cron setups) and recording the handoff in `supervisor-log.md`.

## Direct multi-worker (one supervisor, several workers)

One supervisor can watch several workers directly.

- The common rules apply to each worker separately. Each worker has its own progress file; the supervisor judges each one on its own, and a resume goes to the worker that stalled, not to all of them.
- **Tracking active vs terminal workers**: `scripts/tj-loop-state.py` tracks each target's `terminal` flag in `supervisor-state.json` (mirrored in `supervisor-log.md`). When calling `tick` for multiple workers in the same wake-up, pass `--same-tick` for the 2nd and subsequent workers so `tick` increments once per wake-up. Already-terminal workers return `"skipped": true` (do not re-check, re-log, or re-report).
- **Same pace vs different paces**: when workers run at the same pace, one shared periodic wake-up, `supervisor-state.json`, and `supervisor-log.md` cover them all. When workers run at different paces requiring separate wake-up intervals, run one independent state/log file pair (`supervisor-state-<worker>.json` / `supervisor-log-<worker>.md`) and wake-up job per worker so each schedule is registered and removed independently.
- **Shared exclusive step (`Holding`)**: if workers share a step that cannot run twice at once (e.g. a tool that accepts one run at a time), include in each worker's **initial task instructions** that it must pause before that exclusive step and wait for supervisor release (preventing collisions between wake-ups). Pass `--holding-on <predecessor>` to `tj-loop-state.py tick` (evaluated after `max_wakeups`, and automatically escalating to `Needs judgment` if `<predecessor>` terminates without `Done`). On the wake-up where the active worker clears that step, pass `--released`, send one release instruction to the next queued worker, and log `Released` (never `Stalled` / `resume sent`). If coordination goes beyond simple single-step queuing, use an Orchestrator instead.
- **Shared wake-up removal**: remove the shared periodic wake-up **only when `scripts/tj-loop-state.py tick` returns `"remove_wakeup": true`** (every worker listed in `# meta` is terminal), or on explicit abort.

## Orchestrated (supervisor, orchestrator, and workers)

When work is parallelized behind an orchestrator, the supervisor watches the orchestrator rather than individual workers.

- **Progress files (append-only)**: each worker writes progress to its own file (or updates its lane), and the orchestrator **appends** timestamped rollup entries to the top-level `progress.md` that the supervisor reads (do not rely on in-place table edits alone, which leave tail/line-count markers unchanged). Include this layout in the orchestrator's launch instructions.
- **Resume instructions**: apply the common stall rules to the orchestrator. When top-level `progress.md` does not move across two consecutive wake-ups (after `No change (1/2)`), or the orchestrator is blocked on non-approval input/error, send one resume instruction to the orchestrator with the last recorded state from `progress.md`. Do not send resume instructions directly to individual workers — the orchestrator is responsible for checking and resuming its workers.
- **Handoff and stopping**: if the orchestrator is `Needs judgment` or `Unreachable`, remove the periodic wake-up, **leave the orchestrator and workers running**, and hand off to the human. On explicit abort or teardown, remove the periodic wake-up first, then have the orchestrator stop its workers (or stop worker panes first) before stopping the orchestrator so workers are not left orphaned.

## Adapters

Only the mechanics differ per environment: how the supervisor reads state, how it delivers an instruction, and where the periodic wake-up lives. Before starting, read the adapter for the watched session's (and, if applicable, supervisor's) environment in `adapters/`:

- Claude Code — `adapters/claude-code.md` (native session messaging, or a terminal route: tmux, Herdr, Orca, etc.)
- Codex — `adapters/codex.md` (app-server, or a terminal route: tmux, Herdr, Orca, etc.)
- OpenCode — `adapters/opencode.md` (server API)
- Pi — `adapters/pi.md` (RPC, or an interactive session via a terminal route / helper extension)
- Antigravity (agy) — `adapters/antigravity.md` (ACP, or a terminal route: tmux, Herdr, Orca, etc.)
- Muse (supervisor) — `adapters/muse.md` (built-in cron as periodic wake-up)

## Stopping and handoff

Separate **removing the periodic wake-up** from **stopping the watched session** (read `wakeup_id` from `tj-loop-state.py` output or line 1 of `supervisor-log.md`):

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up when `"remove_wakeup": true` (in direct multi-worker mode, skip this worker on future wake-ups until all workers in `# meta` are terminal). **Do not stop** the watched session — leave its live context intact for the human to inspect or take over. (For headless stdio adapters where a human cannot attach directly, follow the adapter's handoff procedure.)
- **Completion (`Done`)**: remove the periodic wake-up when `"remove_wakeup": true`. If the supervisor spawned a dedicated background/headless process (such as `claude --bg`, `agy acp`, or `pi --mode rpc`), stop it per the adapter; leave interactive TUI panes in place (whether started by the human or by the supervisor).
- **Explicit abort / teardown** (human cancels the run): remove the periodic wake-up first, then stop the watched session (in orchestrated setups, stop workers before or via the orchestrator to avoid orphaned worker processes) following the adapter's specifics.
