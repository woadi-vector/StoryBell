---
inclusion: always
---

# Keep the Kiro usage ledger current

Any competition write-up will rely on `docs/KIRO-USAGE.md`, which lists only Kiro features the repo can prove were used.

- Whenever a Kiro feature is added or changed (hook, steering file, spec, MCP server, custom agent, power, property-based tests, Crew), update `docs/KIRO-USAGE.md` in the same task: status table, evidence paths, and a dated change-log line.
- Tell the user explicitly that the ledger was updated and what was added.
- Mark something "Used" only once it exists in the repo and has actually run. Planned items stay under "Candidates".
- Keep attribution honest: separate what Kiro found from what the author caught in review.
