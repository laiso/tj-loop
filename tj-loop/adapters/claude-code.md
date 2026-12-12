# Adapter: Claude Code

Status: Arrangement A verified end-to-end on Claude Code 2.1.328 (2026-11-19). Arrangement B covers interactive TUI sessions watched by an external supervisor (e.g. Muse) over a terminal multiplexer.

## Arrangement

### A: native session messaging (Claude Code supervisor)

- Worker: a Claude Code session (background).
- Supervisor: another Claude Code session. The write path (`SendMessage`) exists only inside a session, so the supervisor cannot be a plain script.
- Terminal multiplexer: not required.

### B: interactive TUI session in a terminal multiplexer (external supervisor)

Use when the watched session (a worker, or an orchestrator driving other workers) is an interactive `claude` TUI session watched by an external supervisor such as Muse or a cron-driven agent.

- Watched session: an interactive `claude` session running in a terminal multiplexer pane (`tmux`, `Herdr`, `Orca`).
- Supervisor: any external agent that can read the pane and send text to it.
- Terminal multiplexer: required — the pane is the read/write channel.

## Mechanics

### A: native session messaging

- Launch the worker: `claude --bg --dangerously-skip-permissions "<task>"`. Note the printed ID and session name. The task text includes the progress file path and the instruction to append progress (see the common rules in `SKILL.md`).
- Read: the in-session `ListAgents` tool, or `claude agents --json` via Bash. Judge by the session's state: working means in progress, done means finished. The busy/idle status only shows whether a tool call is running at that moment — an idle worker whose state is still working is between steps, so check the progress file before judging. A worker whose last output asks for approval or an answer is blocked.
- Write: the in-session `SendMessage` tool. There is no CLI command for sending into a running session, so this arrangement runs inside the supervisor session.
- Delivery is not immediate: an instruction is read when the worker's current tool call returns, so a long call delays delivery by that call's length. After sending an instruction, wait at least one periodic wake-up interval before judging whether it landed.
- An instruction arrives as a request, not a command: the worker checks it against its own permissions and may decline it. A decline is handled by the common rules (`Needs judgment`).
- Periodic wake-up (heartbeat): `/loop <interval>` in the supervisor session, with a prompt that applies the common rules in `SKILL.md`.
- Stop: stop the `/loop` first; on `Done` or explicit abort, stop the background worker with `claude stop <id>`. On `Needs judgment` (handoff), stop only the `/loop` and leave the worker session intact for the human.

### B: interactive TUI session (terminal route)

- Read: read the pane's visible output (e.g. `herdr pane read <pane>` or `tmux capture-pane -p`) together with `progress.md` and `supervisor-log.md`.
- Write: read the pane first to confirm the input line is empty (leftover text mixes with what you send) and check whether Claude Code is showing a prompt or an approval/selection menu. Send text followed by Enter as a separate key (e.g. `herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter`, or `tmux send-keys`). Key input lands as typed text, not as a `SendMessage` request.
- Periodic wake-up: supplied by the external supervisor's scheduler (e.g. Muse built-in cron or UNIX cron).
- Stop: remove the periodic wake-up first. On handoff (`Needs judgment` or `Unreachable`) or `Done`, leave the interactive session running for the human; stop it in the pane only on explicit abort.
