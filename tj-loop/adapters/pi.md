# Adapter: Pi

Status: not yet run end-to-end; written from the official Pi documentation (RPC mode).

## Arrangement

### A: RPC (the supervisor hosts the worker)

- Worker: a Pi session in a process the supervisor itself spawns in RPC mode (`pi --mode rpc`). RPC is point-to-point: a supervisor can only drive a Pi process it spawned.
- Supervisor: the persistent process that hosts the worker, or an agent driving that host on a periodic wake-up (heartbeat).
- Terminal multiplexer: not required.

### B: an already-running interactive session

- Watched session: an interactive Pi session (worker or orchestrator) started by the human.
- Supervisor: any agent that can read the session file and pane, and drive a terminal (or trigger a pre-loaded helper extension; see Mechanics B).
- Terminal multiplexer: required for the key-input route (`tmux`, `Herdr`, `Orca`); not required if a helper extension was loaded into the worker before startup.

## Mechanics

### A: RPC

- The worker reads LF-delimited JSON commands on stdin and writes events on stdout. A command names its type: `{"type":"prompt","message":"<instruction>"}` starts a run on an idle session; `{"type":"get_state"}` answers with the session state.
- Read: the stdout event stream, plus `get_state` (`isStreaming`, `messageCount`, `pendingMessageCount`); the `agent_settled` event means the worker will not continue on its own.
- Write: `prompt` starts a run on an idle session; `steer` and `follow_up` deliver input while it is streaming. If a permission or approval prompt occurs in RPC mode, respond only if within permissions explicitly delegated to the supervisor (logged as `Approved`); otherwise escalate to `Needs judgment`.
- Periodic wake-up: a timer loop in the host process (it owns the child), or an external scheduler talking to that persistent host.

### B: interactive session

- Read: tail the worker's session file under `~/.pi/agent/sessions/` (match the target session's file; if the worker is the only session, pick the most recently modified file) **and** capture the terminal pane (`herdr pane read <pane>` or `tmux capture-pane -p -t <pane>`) when using the key-input route.
- Write: there is no built-in external write API into a running interactive session.
  - **Terminal key input**: read the pane first to confirm the input line is empty (leftover text mixes with what you send) and check for approval/selection menus (per `SKILL.md`). Because key input cannot be declined by the worker, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor**; otherwise escalate immediately to `Needs judgment`. Send text followed by Enter as a separate key (`herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter`, or `tmux send-keys -t <pane> -l "<instruction>"` + `tmux send-keys -t <pane> Enter`).
  - **Helper extension** *(only usable if loaded into the worker before startup)*: trigger the pre-loaded extension that calls `pi.sendUserMessage` on a signal you control.
- Periodic wake-up: the supervisor's built-in scheduler or an external scheduler (e.g. UNIX cron).

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Arrangement A (headless RPC)**:
  - **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up and keep the child `pi --mode rpc` process alive (because a human cannot attach directly to a point-to-point stdio pipe). Report the session file path under `~/.pi/agent/sessions/` and latest state so the human can inspect it and instruct the supervisor to reply or abort.
  - **Completion (`Done`)** or **Explicit abort / teardown**: remove the periodic wake-up first, then end the child process; the worker session ends with it.
- **Arrangement B (interactive session)**:
  - **Handoff (`Needs judgment` or `Unreachable`)** or **Completion (`Done`)**: remove the periodic wake-up only and leave the interactive session running for the human.
  - **Explicit abort / teardown**: remove the periodic wake-up first, then interrupt the active turn (`Ctrl-C`) or exit the worker session in the pane (for a helper-extension-only setup with no multiplexer pane, leave termination to the human or the extension's stop signal).
