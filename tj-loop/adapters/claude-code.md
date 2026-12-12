# Adapter: Claude Code

Status: Arrangement A verified end-to-end on Claude Code 2.1.328 (2026-11-19). Arrangement B covers interactive TUI sessions watched by an external supervisor (e.g. Muse) over a terminal multiplexer.

## Arrangement

### A: native session messaging (Claude Code supervisor)

- Worker: an external, independent Claude Code session launched in the background (`claude --bg`). Internal subagents spawned inside a single Claude Code session are out of scope for tj-loop.
- Supervisor: another Claude Code session — the sole human-facing interface, which does no task work itself. The write path (`SendMessage`) exists only inside a session, so the supervisor cannot be a plain script.
- Terminal multiplexer: not required.

### B: interactive TUI session in a terminal multiplexer (external supervisor)

Use when the watched session (a worker, or an orchestrator acting as parent of parallel workers — distributing tasks and integrating results) is an external, independent interactive `claude` TUI session watched from outside by a supervisor such as Muse or a cron-driven agent.

- Watched session: an interactive `claude` session running in a terminal multiplexer pane (`tmux`, `Herdr`, `Orca`).
- Supervisor: any external agent that can read the pane and send text to it; the human talks only to the supervisor.
- Terminal multiplexer: required — the pane is the inter-session read/write channel.

## Mechanics

### A: native session messaging

- Launch the worker: `claude --bg "<task>"`. Because Arrangement A cannot approve blocking permission prompts at runtime (`Approved` is not supported via `SendMessage`), any operations meant to run autonomously must be pre-authorized via allow rules or `--dangerously-skip-permissions` (add `--dangerously-skip-permissions` only when full auto-approval is intended). Note the printed ID and session name. The task text includes the progress file path and the instruction to append progress (see the common rules in `SKILL.md`).
- Read: the in-session `ListAgents` tool, or `claude agents --json` via Bash, together with `progress.md` and `supervisor-log.md`. Check both the session's state (`working` / `done`) **and** `progress.md` plus recent output/messages before judging:
  - `busy`/`idle` only shows whether a tool call is running at that moment — an idle worker whose state is still `working` is between steps.
  - Even when the session state reports `done`, verify `progress.md` and recent output/messages before judging `Done` (a session that stopped early or exited on an error is `Stalled` or `Needs judgment`, not `Done` — do not `claude stop <id>` on an incomplete run).
  - Permission prompts, errors, or decline replies arrive in the agent's status/output or as messages back to the supervisor session.
- Write: the in-session `SendMessage` tool, targeting the worker by the session name / agent ID noted at launch. There is no CLI command for sending into a running session, so this arrangement runs inside the supervisor session.
- Delivery is not immediate: an instruction is read when the worker's current tool call returns, so a long call delays delivery by that call's length. After sending an instruction, do not re-judge immediately within the same wake-up turn — wait until the next periodic wake-up tick to judge whether it landed.
- An instruction arrives as a request, not a command: the worker checks it against its own permissions and may decline it. A decline is handled by the common rules (`Needs judgment`). Likewise, because `SendMessage` only lands after a tool call returns and cannot approve a blocking permission prompt on a background worker, any blocking permission prompt (when `--dangerously-skip-permissions` or pre-configured allow rules are not in effect) cannot be approved by the supervisor and must be escalated immediately to `Needs judgment`.
- Periodic wake-up (heartbeat): setting up and removing the schedule is the supervisor's job. Register `/loop <interval> <prompt>` (or invoke the in-session `CronCreate` tool directly) with a prompt that applies the common rules in `SKILL.md` and emits the 3-part status report (`delta` / `blocker` / `next`) on every tick. Record the 8-character cron job ID (visible via `CronList`) on line 1 of `supervisor-log.md`. To remove the periodic wake-up autonomously from inside a wake-up turn, call `CronDelete` with that job ID (reading line 1 of `supervisor-log.md` or calling `CronList` if needed).

### B: interactive TUI session (terminal route)

- Read: read the pane's visible output (e.g. `herdr pane read <pane>` or `tmux capture-pane -p -t <pane>`) together with `progress.md` and `supervisor-log.md`.
- Write: read the pane first to confirm the input line is empty (if non-empty, do not clear or send — escalate to `Needs judgment` per `SKILL.md`) and check whether Claude Code is showing a prompt or an approval/selection menu. Because key input cannot be declined by the watched session, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor** (logged as `Approved`); otherwise escalate immediately to `Needs judgment`. Send text followed by Enter as a separate key (`herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter`, or `tmux send-keys -t <pane> -l "<instruction>"` + `tmux send-keys -t <pane> Enter`).
- Periodic wake-up: configured and removed by the external supervisor (e.g. Muse built-in cron or UNIX cron).

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Arrangement A (native background worker)**:
  - **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up via `CronDelete` only, leave the worker session intact, and report its session ID, session name, and `progress.md` state so the human can attach interactively (`claude attach <id>`) or inspect its output (`claude logs <id>`, `claude agents`). Use `claude --resume <id>` only if the worker process has already stopped.
  - **Completion (`Done`)** or **Explicit abort / teardown**: remove the periodic wake-up via `CronDelete` first, then stop the background worker with `claude stop <id>`.
- **Arrangement B (interactive TUI pane)**:
  - **Handoff (`Needs judgment` or `Unreachable`)** or **Completion (`Done`)**: remove the periodic wake-up first and leave the interactive session running for the human.
  - **Explicit abort / teardown**: remove the periodic wake-up first, then interrupt the active turn (`Ctrl-C`) or exit the watched session in the pane.
