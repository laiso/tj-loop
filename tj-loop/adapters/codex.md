# Adapter: Codex

Status: not yet run end-to-end; written from the official Codex documentation (app-server protocol and CLI).

## Arrangement

### A: app-server (native read/write)

- Worker: a Codex session (thread) hosted on `codex app-server`.
- Supervisor: any agent that can speak LF-delimited JSON-RPC 2.0 to the app-server on a periodic wake-up (heartbeat), preferring its built-in scheduler when available, otherwise an external scheduler such as UNIX cron.
- Terminal multiplexer: not required.
- Transport note: use a **socket listener** (e.g. `codex app-server --listen unix:///tmp/codex.sock`) whenever the supervisor connects per wake-up or a human attaches via `codex --remote <addr>`. The `stdio` transport has no socket address and is only usable by a persistent host process that owns the child process.

### B: plain TUI session in a terminal multiplexer (terminal route)

- Watched session: a standalone interactive `codex` TUI session (worker or orchestrator) that no app-server hosts.
- Supervisor: any agent that can read the rollout file and terminal pane and send key input on a periodic wake-up.
- Terminal multiplexer: required (`tmux`, `Herdr`, or `Orca`).
- Note: both arrangements also work on top of a worker running Codex's own `/goal`; the judgment stays outside either way.

## Mechanics

### A: app-server (native read/write)

- Start or reuse `codex app-server --listen unix:///tmp/codex.sock` (WebSocket transport is documented as experimental). A human-facing TUI can attach to the same server with `codex --remote unix:///tmp/codex.sock`, so the human and the supervisor share the worker.
- Connect per wake-up and speak LF-delimited JSON-RPC 2.0 over the socket:
  - Initialize (new connection / newly started server): `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"clientInfo":{"name":"tj-loop","version":"1.1.0"}}}`
  - Start a new thread (when the supervisor launches a fresh task on its own server): `{"jsonrpc":"2.0","id":2,"method":"thread/start","params":{"cwd":"<workdir>"}}` → returns `threadId`, then send the initial task with `turn/start`.
  - List existing threads (when attaching to a human-started session): `{"jsonrpc":"2.0","id":3,"method":"thread/list","params":{}}`
  - Read a thread: `{"jsonrpc":"2.0","id":4,"method":"thread/read","params":{"threadId":"<threadId>"}}`
  - Start a turn (initial task or resume on an `idle` thread): `{"jsonrpc":"2.0","id":5,"method":"turn/start","params":{"threadId":"<threadId>","input":[{"type":"userMessage","text":"<instruction>"}]}}`
  - Steer a running turn: `{"jsonrpc":"2.0","id":6,"method":"turn/steer","params":{"threadId":"<threadId>","input":[{"type":"userMessage","text":"<instruction>"}]}}`
  - Interrupt a turn: `{"jsonrpc":"2.0","id":7,"method":"turn/interrupt","params":{"threadId":"<threadId>"}}`
- Read: `thread/read` and `thread/list` return a runtime status per thread (`notLoaded` / `idle` / `systemError` / `active`); the `waitingOnApproval` flag on an `active` thread means the worker is waiting for approval. `thread/status/changed` pushes changes; `thread/goal/get` reads the worker's goal state.
- Handling `waitingOnApproval`: `turn/start` only works on an `idle` thread and cannot unblock an `active` thread waiting on approval. On a per-wake-up socket connection (or whenever the requested action is outside delegated permissions), do **not** send `turn/start` — escalate immediately to `Needs judgment` and leave the thread and server running so the human can approve via `codex --remote <addr>`. (Only a persistent host receiving server-initiated approval requests may reply directly, and only within permissions explicitly delegated to the supervisor.)
- Periodic wake-up: the supervisor's built-in scheduler or an external scheduler (e.g. UNIX cron) waking the supervisor.

### B: plain TUI session in a terminal multiplexer (terminal route)

- Read: tail the worker's rollout file under `${CODEX_HOME:-~/.codex}/sessions/YYYY/MM/DD/` (rollout files stay under the session's start-date directory even across midnight; when multiple sessions exist, match by session ID or `cwd`; if only one session exists, pick the most recently modified file) and capture the pane (`tmux capture-pane -p -t <pane>`, or `herdr pane read <pane>`).
- Write: read the pane first to confirm the input line is empty (leftover text mixes with what you send) and check whether Codex is showing an approval or selection menu (per `SKILL.md`). Because key input cannot be declined by the worker, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor**; otherwise escalate immediately to `Needs judgment`. Send text followed by Enter as a separate key: `herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter`, or `tmux send-keys -t <pane> -l "<instruction>"` + `tmux send-keys -t <pane> Enter`. (`herdr agent prompt <agent> "<instruction>"` is an alternative for plain prompt delivery only, not for approval/selection menus.)
- Periodic wake-up: the supervisor's built-in scheduler or an external scheduler (e.g. UNIX cron) waking the supervisor.

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up only. **Do not** send `turn/interrupt` or `Ctrl-C`, and do not stop `codex app-server` — leave any pending approval prompt and live thread context intact for the human.
- **Completion (`Done`)**: remove the periodic wake-up. Leave interactive TUI sessions and shared `codex app-server` instances in place; stop `codex app-server` only if the supervisor spawned it exclusively for this run and no human client is attached.
- **Explicit abort / teardown**: remove the periodic wake-up first, then interrupt the active turn (A: `turn/interrupt`; B: `Ctrl-C` in the pane, or exit the session) and stop `codex app-server` if the supervisor spawned it exclusively for this run.
