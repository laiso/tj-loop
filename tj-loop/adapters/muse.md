# Adapter: Muse (supervisor)

Status: used in resident-agent setups with Muse's built-in cron (not yet covered by an automated end-to-end test suite). Pair with a worker or orchestrator adapter for read/write mechanics.

## Arrangement

- Supervisor: Muse — the **sole human-facing interface** (the human talks only to Muse, never directly to workers or the orchestrator). Muse does no task work itself; it watches external, independent session(s) from outside.
- Scheduler: Muse's built-in cron — **configured, registered, and removed by Muse (the supervisor)** (prefer this over OS cron so the supervisor keeps its session context across wake-ups).
- Watched session: an external, independent worker, or an orchestrator (the parent of parallel workers — distributing tasks and integrating results, for example Claude Code as orchestrator driving Codex workers). Internal subagents are out of scope.
- Terminal multiplexer: depends on the watched session's adapter (required for inter-session communication over a TUI terminal route such as `Herdr` or `tmux`; not required for native inter-session API adapters).

## Mechanics

- Register on start: setting up and removing the cron schedule is Muse's job. When starting a tj-loop run, use Muse's built-in cron scheduling tool to register a recurring job at the chosen interval (e.g. every 15 minutes). Include the target session/pane identifier, the progress file path (`progress.md`), the supervisor log path (`supervisor-log.md`), the instruction to apply the common rules in `SKILL.md`, and the explicit requirement to **post the 3-part status report (`delta` / `blocker` / `next`) to the human's conversation on every wake-up (never stay silent even when there is no change)**. Verify the job is active via Muse's cron list tool, and record its job ID or name on **line 1 (the metadata header)** of `supervisor-log.md` so it remains retrievable even after many log entries or context compaction.
- Periodic wake-up (heartbeat) and state files: Muse's built-in cron wakes the supervisor session on each tick. Do not rely on manual check-ins. On every tick — including `Progressing` and `No change (1/2)` — post the 3-part status report to the human's conversation and append one line to `supervisor-log.md`. Even though Muse's built-in cron preserves session context, still read `progress.md` (read-only) and read and append `supervisor-log.md` on every wake-up as the source of truth (so supervision survives context compaction, restarts, or isolated cron turns).
- Read and write: follow the adapter for the watched session — for example, `adapters/claude-code.md` (Arrangement B), `adapters/codex.md` (Arrangement B), or `adapters/antigravity.md` (Arrangement B) for terminal multiplexers, or the target's native API.
  - For a terminal multiplexer route (e.g. Herdr or tmux): read with `herdr pane read <pane>` (or `tmux capture-pane -p -t <pane>`), check `progress.md` and `supervisor-log.md`, verify the pane's input line is empty (if non-empty, do not clear or send — escalate to `Needs judgment` per `SKILL.md`) and check for approval/selection menus (**only select an approval option within permissions explicitly delegated to the supervisor**, logged as `Approved`; otherwise escalate to `Needs judgment`), then write with `herdr pane send-text <pane> "<instruction>"` + `herdr pane send-keys <pane> enter` (or `tmux send-keys -t <pane> -l "<instruction>"` + `tmux send-keys -t <pane> Enter`).
  - When watching an orchestrator, remember that the orchestrator is the parent of its workers (distributing tasks and integrating results); Muse watches from outside, reads the top-level `progress.md` (append-only rollups), judges progress, reports to the human, and sends any resume instruction to the orchestrator rather than directly to individual workers.
- Handoff: when the watched session is `Needs judgment` or `Unreachable`, report the handoff to the human in Muse's conversation, append the handoff to `supervisor-log.md`, remove the cron job (unless other active workers still share it — see below), and **leave the watched session running** so the human can inspect or take over with context intact.

## Stopping and handoff

(When one Muse cron job watches multiple workers directly, follow `SKILL.md`'s shared wake-up rule: skip finished/handed-off workers based on their latest `supervisor-log.md` entry and remove the cron job only when every worker in `# meta` is terminal.)

- **Handoff (`Needs judgment` or `Unreachable`)**: read line 1 (metadata header) of `supervisor-log.md` — or check Muse's cron list tool — to get the job ID/name, and remove (deregister) the Muse built-in cron job only (once no active workers remain). **Do not stop** the watched worker or orchestrator.
- **Completion (`Done`)**: report the final completion summary to the human in Muse's conversation, append `Done` to `supervisor-log.md`, and remove the Muse built-in cron job first (once all watched workers in `# meta` are terminal). Leave interactive TUI sessions in place for the human; stop the watched session only if Muse spawned it as a dedicated background/headless process.
- **Explicit abort / teardown**: remove the Muse built-in cron job first so no further wake-ups fire, then stop the watched worker or orchestrator (and any remaining workers) following its adapter's stopping instructions.
