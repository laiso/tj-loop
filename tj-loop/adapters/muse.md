# Adapter: Muse (supervisor)

Status: describes Muse as a resident supervisor using its built-in cron; pair with a worker or orchestrator adapter for read/write mechanics.

## Arrangement

- Supervisor: Muse, running as a resident agent that interacts with the human.
- Scheduler: Muse's built-in cron (use this instead of OS cron so the supervisor keeps its session context across wake-ups).
- Watched session: a worker or an orchestrator driving parallel workers (for example, Claude Code as orchestrator driving Codex workers).
- Terminal multiplexer: depends on the watched session's adapter (required for a TUI terminal route such as Herdr or tmux; not required for native/API adapters).

## Mechanics

- Register on start: when starting a tj-loop run, register a recurring job in Muse's built-in cron at the chosen interval (e.g. every 15 minutes). Include the target session identifier, the progress file path (`progress.md`), the supervisor log path (`supervisor-log.md`), and the instruction to apply the common rules in `SKILL.md`.
- Periodic wake-up (heartbeat): Muse's built-in cron wakes the supervisor session on each tick. Do not rely on manual check-ins.
- Read and write: follow the adapter for the watched session (for example, `adapters/codex.md` or `adapters/antigravity.md` for a terminal multiplexer such as Herdr or tmux, or the target's native channel). When watching an orchestrator, read the top-level `progress.md` and send any resume instruction to the orchestrator rather than directly to individual workers.
- Handoff: when the watched session is Done, Needs judgment, or unreachable, report the summary or handoff to the human in Muse's conversation, append the handoff to `supervisor-log.md`, and remove the cron job.

## Stopping

- Remove (deregister) the Muse built-in cron job first so no further wake-ups fire after completion or handoff.
- Then stop the watched worker or orchestrator if it is still running, following its adapter's stopping instructions.
