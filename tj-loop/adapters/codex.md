# Adapter: Codex

Status: not yet run end-to-end; written from the official Codex documentation (app-server protocol and CLI).

## Arrangement

- Worker: a Codex session (thread).
- Supervisor: any agent that can run on a periodic wake-up (preferring its built-in scheduler when available, otherwise an external scheduler such as UNIX cron) and either speak JSON-RPC to the app-server (Arrangement A) or drive a terminal (Arrangement B).
- Terminal multiplexer: not required for A; required for B (a multiplexer such as `tmux`, `Herdr`, or `Orca` hosts the worker's TUI).
- Note: this adapter also works on top of a worker that runs Codex's own `/goal`; the judgment stays outside either way.

## Mechanics

### A: app-server (native read/write)

- Run the worker's threads on `codex app-server` (e.g. `codex app-server --listen unix:///tmp/codex.sock`, or the default Unix socket / stdio transport; WebSocket transport is documented as experimental). A human-facing TUI can attach to the same server with `codex --remote <addr>`, so the human and the supervisor share the worker.
- Connect per wake-up and speak LF-delimited JSON-RPC 2.0 over the socket:
  - List threads: `{"jsonrpc":"2.0","id":1,"method":"thread/list","params":{}}`
  - Read a thread: `{"jsonrpc":"2.0","id":2,"method":"thread/read","params":{"threadId":"<threadId>"}}`
  - Start a resume turn on an idle thread: `{"jsonrpc":"2.0","id":3,"method":"turn/start","params":{"threadId":"<threadId>","input":[{"type":"userMessage","text":"<instruction>"}]}}`
  - Steer a running turn: `{"jsonrpc":"2.0","id":4,"method":"turn/steer","params":{"threadId":"<threadId>","input":[{"type":"userMessage","text":"<instruction>"}]}}`
  - Interrupt a turn: `{"jsonrpc":"2.0","id":5,"method":"turn/interrupt","params":{"threadId":"<threadId>"}}`
- Read: `thread/read` and `thread/list` return a runtime status per thread (`notLoaded` / `idle` / `systemError` / `active`); the `waitingOnApproval` flag on an active thread means the worker is blocked. `thread/status/changed` pushes changes; `thread/goal/get` reads the worker's goal state.
- Write: `turn/start` starts a new turn on an idle thread (this is the resume instruction); `turn/steer` adds input to a running turn; `turn/interrupt` stops a turn.
- Periodic wake-up (heartbeat): the supervisor's built-in scheduler or an external scheduler (e.g. UNIX cron) waking the supervisor.

### B: plain TUI session in a terminal multiplexer (terminal route)

Use when the worker is a standalone `codex` TUI session that no app-server hosts.

- Read: tail the worker's rollout file under `$CODEX_HOME/sessions/YYYY/MM/DD/` (pick the file for the worker's session; if the worker is the only session, the most recently modified one) and capture the pane (`tmux capture-pane -p`, or `herdr pane read <pane>`).
- Write: read the pane first to confirm the input line is empty (leftover text mixes with what you send) and check whether Codex is showing an approval or selection menu (per `SKILL.md`). Send key input — `herdr pane send-text <pane> "<instruction>"` followed by `herdr pane send-keys <pane> enter` (or `tmux send-keys` with Enter as a separate key). (`herdr agent prompt <agent> "<instruction>"` is an alternative for plain prompt delivery only, not for approval/selection menus.) Key input lands as typed text, not as a request the worker can decline.
- Periodic wake-up: the supervisor's built-in scheduler or an external scheduler (e.g. UNIX cron) waking the supervisor.

## Stopping and handoff

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up only. **Do not** send `turn/interrupt` or `Ctrl-C`, and do not stop `codex app-server` — leave any pending approval prompt and live thread context intact for the human.
- **Completion (`Done`)**: remove the periodic wake-up. Leave interactive TUI sessions and shared `codex app-server` instances in place; stop `codex app-server` only if the supervisor spawned it exclusively for this run and no human client is attached.
- **Explicit abort / teardown**: remove the periodic wake-up first, then interrupt the active turn (A: `turn/interrupt`; B: `Ctrl-C` in the pane) and stop `codex app-server` if the supervisor spawned it exclusively for this run.
