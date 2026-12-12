# Adapter: Codex

Status: not yet run end-to-end; written from the official Codex documentation (app-server protocol and CLI).

## Arrangement

### A: app-server (native read/write)

- Watched session: an external, independent Codex session (thread — worker or orchestrator) hosted on `codex app-server` (internal subagents are out of scope).
- Supervisor: any agent that can speak LF-delimited JSON-RPC 2.0 to the app-server on a periodic wake-up (heartbeat); the human talks only to the supervisor, and the supervisor sets up and removes the schedule (preferring its built-in scheduler when available, otherwise an external scheduler such as UNIX cron).
- Terminal multiplexer: not required.
- Transport note: use a **socket listener** (e.g. `codex app-server --listen unix:///tmp/codex.sock`) whenever the supervisor connects per wake-up or needs the session to remain inspectable via `codex --remote <addr>` on handoff. The `stdio` transport has no socket address and is only usable by a persistent host process that owns the child process.

### B: plain TUI session in a terminal multiplexer (terminal route)

- Watched session: a standalone, independent interactive `codex` TUI session (a worker, or an orchestrator acting as parent of parallel workers) that no app-server hosts.
- Supervisor: any external agent that can read the rollout file and terminal pane and send key input on a periodic wake-up; the human talks only to the supervisor.
- Terminal multiplexer: required (`tmux`, `Herdr`, or `Orca`) — the pane is the inter-session read/write channel.
- Note: both arrangements also work on top of a watched session running Codex's own `/goal`; unlike `/goal` (which loops inside the same session doing the work), the tj-loop supervisor does no task work itself and judges from outside.

## Mechanics

### A: app-server (native read/write)

- Start or reuse `codex app-server --listen unix:///tmp/codex.sock` (WebSocket transport is documented as experimental). A TUI client can attach to the same server with `codex --remote unix:///tmp/codex.sock` if inspection is needed on handoff.
- Connect per wake-up and speak LF-delimited JSON-RPC 2.0 over the socket (`turn/start` returns once accepted and the server continues running the turn after the per-wake-up socket client disconnects):
  - Initialize (new connection / newly started server): `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"clientInfo":{"name":"tj-loop","version":"1.1.0"}}}`
  - Start a new thread (when the supervisor launches a fresh task on its own server): `{"jsonrpc":"2.0","id":2,"method":"thread/start","params":{"cwd":"<workdir>"}}` → returns `threadId`, then send the initial task with `turn/start`.
  - List existing threads (when attaching to an already-running session): `{"jsonrpc":"2.0","id":3,"method":"thread/list","params":{}}`
  - Read a thread with turn history (required to inspect recent output and obtain the active `<turnId>`): `{"jsonrpc":"2.0","id":4,"method":"thread/read","params":{"threadId":"<threadId>","includeTurns":true}}`
  - Resume/reload an unloaded (`notLoaded`) thread: `{"jsonrpc":"2.0","id":5,"method":"thread/resume","params":{"threadId":"<threadId>"}}`
  - Start a turn (initial task or resume on an `idle` thread): `{"jsonrpc":"2.0","id":6,"method":"turn/start","params":{"threadId":"<threadId>","input":[{"type":"text","text":"<instruction>"}]}}`
  - Steer a running turn (requires the current active `<turnId>` from `thread/read`): `{"jsonrpc":"2.0","id":7,"method":"turn/steer","params":{"threadId":"<threadId>","expectedTurnId":"<turnId>","input":[{"type":"text","text":"<instruction>"}]}}`
  - Interrupt a running turn (requires `<turnId>`): `{"jsonrpc":"2.0","id":8,"method":"turn/interrupt","params":{"threadId":"<threadId>","turnId":"<turnId>"}}`
- Read: `thread/read` (with `"includeTurns":true`) and `thread/list` return a runtime status per thread (`notLoaded` / `idle` / `systemError` / `active`), read together with `progress.md` and `supervisor-log.md`; `activeFlags` on an `active` thread may include `"waitingOnApproval"` or `"waitingOnUserInput"`. `thread/status/changed` pushes changes; `thread/goal/get` reads the session's goal state.
- Handling each non-idle state:
  - `waitingOnApproval` or `waitingOnUserInput` (`active`): `turn/start` only works on an `idle` thread and cannot unblock an `active` thread waiting on approval or tool user-input requests. On a per-wake-up socket connection (or whenever the requested action is outside delegated permissions), do **not** send `turn/start` — escalate immediately to `Needs judgment` and leave the thread and server running so the human can respond via `codex --remote <addr>`. (Only a persistent host receiving server-initiated approval/input requests may reply directly, and only within permissions explicitly delegated to the supervisor.)
  - `active` (no `waitingOnApproval` / `waitingOnUserInput`, stalled with no output or `progress.md` change across two consecutive wake-ups): send one `turn/steer` nudge (with `expectedTurnId`), or `turn/interrupt` (with `turnId`) followed by `turn/start` if the turn is hung.
  - `systemError`: blocked on error — send one `turn/start` resume instruction; if the error persists or `turn/start` fails, escalate to `Needs judgment`.
  - `notLoaded`: cannot `turn/start` directly on an unloaded thread; call `thread/resume` first to reload the thread, then inspect/resume (if `thread/resume` fails, escalate to `Needs judgment` / `Unreachable`).
- Periodic wake-up: configured and removed by the supervisor (using its built-in scheduler or an external scheduler such as UNIX cron).

### B: plain TUI session in a terminal multiplexer (terminal route)

- Read: tail the watched session's rollout file under `${CODEX_HOME:-~/.codex}/sessions/YYYY/MM/DD/` (rollout files stay under the session's start-date directory even across midnight; when multiple sessions exist, match by session ID or `cwd`; if only one session exists, pick the most recently modified file) and capture the pane (`tmux capture-pane -p -t <pane>`, or `herdr pane read <pane>`), together with `progress.md` and `supervisor-log.md`.
- Write: read the pane first to confirm the input line is empty (if non-empty, do not clear or send — escalate to `Needs judgment` per `SKILL.md`) and check whether Codex is showing an approval or selection menu. Because key input cannot be declined by the watched session, **only select an approval option if the requested action is within permissions explicitly delegated to the supervisor** (logged as `Approved`); otherwise escalate immediately to `Needs judgment`. Send text followed by Enter as a separate key: `herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter`, or `tmux send-keys -t <pane> -l "<instruction>"` + `tmux send-keys -t <pane> Enter`. (`herdr agent prompt <agent> "<instruction>"` is an alternative for plain prompt delivery only, not for approval/selection menus.)
- Periodic wake-up: configured and removed by the supervisor (using its built-in scheduler or an external scheduler such as UNIX cron).

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up only. **Do not** send `turn/interrupt` or `Ctrl-C`, and do not stop `codex app-server` — leave any pending approval prompt and live thread context intact for the human.
- **Completion (`Done`)**: remove the periodic wake-up. Leave interactive TUI sessions and shared `codex app-server` instances in place; stop `codex app-server` only if the supervisor spawned it exclusively for this run and is certain no human client may be attached.
- **Explicit abort / teardown**: remove the periodic wake-up first, then interrupt the active turn (A: `turn/interrupt` with `turnId`; B: `Ctrl-C` in the pane, or exit the session) and stop `codex app-server` if the supervisor spawned it exclusively for this run.
