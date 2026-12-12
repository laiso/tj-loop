# Adapter: Antigravity (agy)

Status: Arrangement A verified in part on Antigravity CLI 1.5.12 (2026-11-19): `initialize`, `session/new`, `session/prompt`, and the streamed `session/update` notifications worked end to end for a single task; `session/list` and `session/load` were not confirmed. Arrangement B is the form running in the WSH 2026 mock campaign (Neon pass, from 2026-11-19).

## Arrangement

### A: ACP (the supervisor hosts the watched session)

- Watched session: an external, independent Antigravity session inside a persistent `agy acp` child process spawned and kept alive by the supervisor's host process for the duration of the task (not an internal subagent — internal subagents are out of scope). Headless: no terminal, no screen.
- Supervisor: a persistent host process or agent driving that host over ACP (LF-delimited JSON-RPC 2.0 over stdio); does no task work itself and acts as the sole human-facing interface.
- Terminal multiplexer: not required.
- Sign-in: the `agy acp` process must run where the user's Antigravity sign-in is reachable — inside the user's desktop session. From a bare SSH shell, `session/new` fails with "Authentication required"; run `agy acp --login` once in that context first, or start the supervisor inside the desktop session.

### B: interactive TUI session in a terminal multiplexer

- Watched session: an external, independent interactive `agy` session (a worker, or an orchestrator acting as parent of parallel workers) running in a terminal pane (a multiplexer such as `tmux`, `Herdr`, or `Orca`).
- Supervisor: any external agent that can read the pane and send text to it; the human talks only to the supervisor.
- Terminal multiplexer: required (e.g. `tmux`, `Herdr`, `Orca`) — the pane is the inter-session read/write channel. ACP cannot attach to an interactive session, and an already-running interactive session cannot be taken over by Arrangement A.

## Mechanics

### A: ACP

- Spawn `agy acp` and keep it alive for the task. Add `--dangerously-skip-permissions` only when no permission prompts should reach the supervisor. Send LF-delimited JSON-RPC 2.0 on stdin and read messages on stdout:
  - Initialize: `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1}}`
  - Create session: `{"jsonrpc":"2.0","id":2,"method":"session/new","params":{"cwd":"<workdir>","mcpServers":[]}}` → returns `sessionId` (the binding between supervisor and watched session).
  - Send instruction (initial task after `session/new`, or resume instruction): `{"jsonrpc":"2.0","id":3,"method":"session/prompt","params":{"sessionId":"<sessionId>","prompt":[{"type":"text","text":"<instruction>"}]}}` (returns when the turn ends).
  - Cancel running turn: `{"jsonrpc":"2.0","id":4,"method":"session/cancel","params":{"sessionId":"<sessionId>"}}`
  - Close session: `{"jsonrpc":"2.0","id":5,"method":"session/close","params":{"sessionId":"<sessionId>"}}`
- Read: `session/update` notifications stream the watched session's reply text, each tool call and its result, token usage, and the session title, read together with `progress.md` and `supervisor-log.md`.
- Hung in-flight `session/prompt`: if a previous `session/prompt` has not returned and neither `session/update` nor `progress.md` advances across two consecutive wake-ups (`Stalled`), send `session/cancel` first to unblock the hung turn, then send one resume `session/prompt` (if cancel fails, escalate to `Needs judgment`).
- Permission requests (`session/request_permission`): this is a server-to-client JSON-RPC request while `session/prompt` is in flight. If the requested action is within permissions explicitly delegated to the supervisor, answer with a JSON-RPC response selecting an allowed option (`{"jsonrpc":"2.0","id":<reqId>,"result":{"outcome":{"outcome":"selected","optionId":"<allowOptionId>"}}}`) and log `Approved` (per `SKILL.md`). If outside delegated permissions (or when unsure), do **not** reply to `session/request_permission` (leave the request pending — do not auto-approve or reject it) — escalate immediately to `Needs judgment`.
- Periodic wake-up (heartbeat): configured and removed by the supervisor — a timer loop in the host process keeping `agy acp` alive (or an external scheduler talking to that persistent host).

### B: interactive session

- Read: read the pane's visible output (e.g. `herdr pane read <pane>` or `tmux capture-pane -p -t <pane>`) together with `progress.md` and `supervisor-log.md`.
- Write: read the pane first to confirm the input line is empty (if non-empty, do not clear or send — escalate to `Needs judgment` per `SKILL.md`) and check whether `agy` is showing an approval or selection menu. Because key input cannot be declined by the watched session, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor** (logged as `Approved`); otherwise escalate immediately to `Needs judgment`. Send text to the pane, then Enter as a separate key (`herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter`, or `tmux send-keys -t <pane> -l "<instruction>"` + `tmux send-keys -t <pane> Enter`).
- Periodic wake-up: configured and removed by the supervisor (using its built-in scheduler or an external scheduler such as UNIX cron).

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Arrangement A (headless stdio)**:
  - **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up and keep the `agy acp` child process alive (because a human cannot attach directly to a stdio ACP pipe). Report the `sessionId`, pending `session/request_permission` (if any), and latest `session/update` state so the human can decide and have the supervisor relay the response or cancel. (When using a host process timer rather than an interactive agent supervisor, expose a control interface such as a local socket or stdin so the human can send the relay or cancel decision after the timer stops.)
  - **Completion (`Done`)**: remove the periodic wake-up, then `session/close` or end the `agy acp` process.
  - **Explicit abort / teardown**: remove the periodic wake-up first, send `session/cancel`, then `session/close` or end the `agy acp` process.
- **Arrangement B (interactive pane)**:
  - **Handoff (`Needs judgment` or `Unreachable`)** or **Completion (`Done`)**: remove the periodic wake-up only and leave the watched session running in the pane for the human.
  - **Explicit abort / teardown**: remove the periodic wake-up first, then interrupt the active turn (`Ctrl-C`) or exit the watched session in the pane.
