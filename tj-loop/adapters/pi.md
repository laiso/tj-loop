# Adapter: Pi

Status: not yet run end-to-end; written from the official Pi documentation (RPC mode).

## Arrangement

### A: RPC (the supervisor hosts the watched session)

- Watched session: an external, independent Pi session in a process the supervisor itself spawns in RPC mode (`pi --mode rpc`, not an internal subagent — internal subagents are out of scope). RPC is point-to-point: a supervisor can only drive a Pi process it spawned.
- Supervisor: the persistent process that hosts the watched session, or an agent driving that host on a periodic wake-up (heartbeat); does no task work itself and acts as the sole human-facing interface.
- Terminal multiplexer: not required.

### B: interactive TUI session in a terminal multiplexer (or helper extension)

- Watched session: an external, independent interactive Pi session (a worker, or an orchestrator acting as parent of parallel workers).
- Supervisor: any external agent that can read the session file and pane, and drive a terminal (or trigger a pre-loaded helper extension; see Mechanics B); the human talks only to the supervisor.
- Terminal multiplexer: required for the inter-session key-input route (`tmux`, `Herdr`, `Orca`); not required if a helper extension was loaded into the watched session before startup (note: without a multiplexer pane, the supervisor cannot inspect live TUI approval menus or detect a non-empty input line).

## Mechanics

### A: RPC

- The watched session reads LF-delimited JSON commands on stdin and writes events on stdout:
  - Start or resume on an idle (`agent_settled`) session: `{"type":"prompt","message":"<instruction>"}`
  - Query state: `{"type":"get_state"}`
  - Redirect while streaming (optional): `{"type":"steer","message":"<instruction>"}` or `{"type":"follow_up","message":"<instruction>"}`
- Read: the stdout event stream, plus `get_state` (`isStreaming`, `messageCount`, `pendingMessageCount`), together with `progress.md` and `supervisor-log.md`; the `agent_settled` event means the watched session will not continue on its own.
- Write: use `prompt` for the initial task and for resuming an idle (`agent_settled`) session. If `isStreaming` stays true with no output or `progress.md` movement across two consecutive wake-ups (`Stalled`), send one `steer` instruction (or escalate to `Needs judgment` if it still does not advance).
- Permission/approval prompts: this RPC adapter does not define a verified runtime approval-response command (`Approved` is not supported in RPC mode). Pre-configure any delegated permissions before launch; if an approval prompt blocks execution in RPC mode, escalate immediately to `Needs judgment`.
- Periodic wake-up: configured and removed by the supervisor — a timer loop in the host process (it owns the child), or an external scheduler talking to that persistent host.

### B: interactive session

- Read: tail the watched session's file under `~/.pi/agent/sessions/` (when multiple session files exist, match by `cwd` or session metadata header; if only one session exists, pick the most recently modified file) **and** capture the terminal pane (`herdr pane read <pane>` or `tmux capture-pane -p -t <pane>`) when using the key-input route, together with `progress.md` and `supervisor-log.md`.
- Write: there is no built-in external write API into a running interactive session.
  - **Terminal key input**: read the pane first to confirm the input line is empty (if non-empty, do not clear or send — escalate to `Needs judgment` per `SKILL.md`) and check for approval/selection menus. Because key input cannot be declined by the watched session, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor** (logged as `Approved`); otherwise escalate immediately to `Needs judgment`. Send text followed by Enter as a separate key (`herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter`, or `tmux send-keys -t <pane> -l "<instruction>"` + `tmux send-keys -t <pane> Enter`).
  - **Helper extension** *(only usable if loaded into the watched session before startup; cannot inspect TUI menus or a non-empty input line without a multiplexer pane)*: trigger the pre-loaded extension that calls `pi.sendUserMessage` on a signal you control.
- Periodic wake-up: configured and removed by the supervisor (using its built-in scheduler or an external scheduler such as UNIX cron).

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Arrangement A (headless RPC)**:
  - **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up and keep the child `pi --mode rpc` process alive (because a human cannot attach directly to a point-to-point stdio pipe). Report the session file path under `~/.pi/agent/sessions/` and latest state so the human can inspect it and instruct the supervisor to reply or abort. (When using a host process timer rather than an interactive agent supervisor, expose a control interface such as a local socket or stdin so the human can send the reply or abort command after the timer stops.)
  - **Completion (`Done`)** or **Explicit abort / teardown**: remove the periodic wake-up first, then end the child process; the watched session ends with it.
- **Arrangement B (interactive session)**:
  - **Handoff (`Needs judgment` or `Unreachable`)** or **Completion (`Done`)**: remove the periodic wake-up only and leave the interactive session running for the human.
  - **Explicit abort / teardown**: remove the periodic wake-up first, then interrupt the active turn (`Ctrl-C`) or exit the watched session in the pane (for a helper-extension-only setup with no multiplexer pane, leave termination to the human or the extension's stop signal).
