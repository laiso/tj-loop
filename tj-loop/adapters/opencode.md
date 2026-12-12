# Adapter: OpenCode

Status: not yet run end-to-end; written from the official OpenCode documentation (server API). This adapter covers OpenCode as the **watched session** (`opencode serve`); using OpenCode's in-session `/schedule` as a supervisor scheduler is not yet documented as a separate supervisor adapter.

## Arrangement

- Watched session: an OpenCode session (worker or orchestrator) served by `opencode serve`. A session a human drives in the TUI is the same session, because the TUI is a client of the server.
- Supervisor: any agent that can make HTTP calls on a periodic wake-up (heartbeat), preferring its built-in scheduler when available, otherwise an external scheduler such as UNIX cron.
- Terminal multiplexer: not required.

## Mechanics

- Run (or reuse) `opencode serve` (default port `4096`).
- The API differs between OpenCode 1.x and 2.x. Check the version of the binary serving the watched session (`opencode --version` on that host) before choosing endpoints.
- Create or locate session:
  - To attach to an existing human-started session, list sessions (`GET /api/session` on 2.x; `GET /session` on 1.x) to get `{sessionID}`.
  - When the supervisor starts a fresh `opencode serve` with no existing session, create one first (`POST /api/session` on 2.x; `POST /session` on 1.x) and send the initial task using the Write endpoint below.
- Read:
  - **2.x**: `GET /api/session` (list sessions), `GET /api/session/active` (active/running state), and `GET /api/session/{sessionID}/message` (message timeline, latest output, and pending approval/input prompts); or the SDK (`@opencode/client`: `client.session.*`, `client.event.subscribe()`).
  - **1.x**: `GET /session` (list sessions), `GET /session/status` (`busy`/`idle` per session), and `GET /session/{sessionID}/message` (message timeline, latest output, and pending approval/input prompts).
- Write: send a JSON body with `Content-Type: application/json`:
  ```json
  {"parts":[{"type":"text","text":"<instruction>"}]}
  ```
  - **2.x**: `POST /api/session/{sessionID}/prompt` — a prompt sent to an idle session restarts its agent loop (initial task or resume instruction). Because this endpoint is synchronous and blocks until the turn finishes (or until a pending approval prompt is resolved), **dispatch it asynchronously in the background** (e.g. a detached background `curl ... &` or non-blocking HTTP/SDK call that will not abort the server-side turn when the wake-up turn ends), immediately append to `supervisor-log.md`, and end the wake-up turn so the supervisor never blocks or deadlocks on long turns or approval prompts.
  - **1.x**: `POST /session/{sessionID}/prompt_async` (returns `204 No Content` immediately).
- Pending approval prompts: if the message timeline (`GET /api/session/{sessionID}/message` on 2.x or `GET /session/{sessionID}/message` on 1.x) shows a pending permission/approval prompt, do **not** send `/prompt` or `/prompt_async` (which only resume an idle loop) — escalate to `Needs judgment` and leave `opencode serve` running so the human can approve in the TUI client.
- Authentication: if the server requires authentication, send the credentials it was started with on every request. A rejected request (`401`) means the session is `Unreachable` (apply the `Unreachable` common rule in `SKILL.md`).
- Periodic wake-up: the supervisor's built-in scheduler or an external scheduler (e.g. UNIX cron); the supervisor is just an HTTP client. (OpenCode 2 also has an internal `/goal` and `/schedule`; neither is required on the worker side.)

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up only. **Do not** stop `opencode serve` or abort the session — the human needs the server running to attach with the TUI client and inspect or take over.
- **Completion (`Done`)**: remove the periodic wake-up. Leave the watched session as is; stop `opencode serve` only if the supervisor started it exclusively for this run and no human TUI is attached.
- **Explicit abort / teardown**: remove the periodic wake-up first, abort the running session (`POST /api/session/{sessionID}/abort` on 2.x; `POST /session/{sessionID}/abort` on 1.x), and stop `opencode serve` if the supervisor started it.
