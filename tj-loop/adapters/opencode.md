# Adapter: OpenCode

Status: not yet run end-to-end; written from the official OpenCode documentation (server API). This adapter covers OpenCode as the **watched session** (`opencode serve`); using OpenCode's in-session `/schedule` as a supervisor scheduler is not yet documented as a separate supervisor adapter.

## Arrangement

- Watched session: an external, independent OpenCode session (worker or orchestrator) served by `opencode serve` (internal subagents are out of scope). To keep the session inspectable via a TUI client on handoff on OpenCode 2.x, start the server explicitly with `opencode serve` (a TUI can connect with `opencode --server http://127.0.0.1:4096`, or use `opencode service` with `opencode api`).
- Supervisor: any external agent that can make HTTP calls on a periodic wake-up (heartbeat); the human talks only to the supervisor, and the supervisor sets up and removes the schedule (preferring its built-in scheduler when available, otherwise an external scheduler such as UNIX cron).
- Terminal multiplexer: not required.

## Mechanics

- Run (or reuse) `opencode serve` (default port `4096`).
- The API differs between OpenCode 1.x and 2.x. Check the version of the binary serving the watched session (`opencode --version` on that host) before choosing endpoints.
- Create or locate session:
  - To attach to an already-running session, list sessions (`GET /api/session` on 2.x; `GET /session` on 1.x) to get `{sessionID}`.
  - When the supervisor starts a fresh `opencode serve` with no existing session, create one first (`POST /api/session` on 2.x; `POST /session` on 1.x) and send the initial task using the Write endpoint below.
- Read (together with `progress.md` and `supervisor-log.md`):
  - **2.x**: `GET /api/session` (list sessions), `GET /api/session/active` (active/running state), and `GET /api/session/{sessionID}/message` (message timeline, latest output, and pending approval/input prompts); or the SDK (`@opencode/client`: `client.session.*`, `client.event.subscribe()`).
  - **1.x**: `GET /session` (list sessions), `GET /session/status` (`busy`/`idle` per session), and `GET /session/{sessionID}/message` (message timeline, latest output, and pending approval/input prompts).
- Write: build the JSON body safely (e.g. via `jq -n --arg text "$INSTRUCTION" '{parts:[{type:"text",text:$text}]}'`) and send with `Content-Type: application/json`:
  - **2.x**: `POST /api/session/{sessionID}/prompt` — a prompt sent to an idle session restarts its agent loop (initial task or resume instruction). Because this endpoint is synchronous and blocks until the turn finishes (or until a pending approval prompt is resolved), **dispatch it in a detached background process** using per-session log files (overwritten on each send so concurrent workers never collide and stale HTTP statuses never mix in):
    ```bash
    PAYLOAD=$(jq -n --arg text "$INSTRUCTION" '{parts:[{type:"text",text:$text}]}')
    nohup curl -sS -o "/tmp/opencode-prompt-${SESSION_ID}.out" -w "%{http_code}\n" \
      -X POST "http://127.0.0.1:4096/api/session/${SESSION_ID}/prompt" \
      -H "Content-Type: application/json" \
      --data-raw "$PAYLOAD" > "/tmp/opencode-prompt-${SESSION_ID}.status" 2> "/tmp/opencode-prompt-${SESSION_ID}.err" </dev/null &
    ```
    When sending a resume during a wake-up, record the `Stalled` (`resume sent`) judgment in `supervisor-log.md` per `SKILL.md` and end the wake-up turn. On the next wake-up, check `/tmp/opencode-prompt-${SESSION_ID}.status` and `.err` alongside the Read endpoints (a `401` means `Unreachable`; a `4xx`/`5xx` means delivery failed).
  - **1.x**: `POST /session/{sessionID}/prompt_async` (returns `204 No Content` immediately; check the HTTP status directly).
- Pending approval prompts (`Approved` not supported over HTTP): this adapter does not send runtime approval responses over HTTP; pre-configure any permissions meant to run autonomously in OpenCode's server/session settings. If the message timeline (`GET /api/session/{sessionID}/message` on 2.x or `GET /session/{sessionID}/message` on 1.x) shows a pending permission/approval prompt, do **not** send `/prompt` or `/prompt_async` — escalate immediately to `Needs judgment` and leave `opencode serve` running so the human can approve in the TUI client.
- Authentication: if the server requires authentication, send the credentials it was started with on every request. A rejected request (`401`) means the session is `Unreachable` (apply the `Unreachable` common rule in `SKILL.md`).
- Periodic wake-up: configured and removed by the supervisor (using its built-in scheduler or an external scheduler such as UNIX cron); the supervisor is just an HTTP client. (OpenCode 2 also has an internal `/goal` and `/schedule`; unlike `/goal`, the tj-loop supervisor does no task work itself and watches an external independent session from outside — neither `/goal` nor `/schedule` is required on the watched session side.)

## Stopping and handoff

(When one periodic wake-up watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers and remove the shared wake-up only when all workers in `# meta` are terminal.)

- **Handoff (`Needs judgment` or `Unreachable`)**: remove the periodic wake-up only. **Do not** stop `opencode serve` or abort the session — the human needs the server running to attach with the TUI client and inspect or take over.
- **Completion (`Done`)**: remove the periodic wake-up. Leave the watched session as is; stop `opencode serve` only if the supervisor started it exclusively for this run and is certain no human TUI may be attached.
- **Explicit abort / teardown**: remove the periodic wake-up first, abort the running session (`POST /api/session/{sessionID}/abort` on 2.x; `POST /session/{sessionID}/abort` on 1.x), and stop `opencode serve` if the supervisor started it.
