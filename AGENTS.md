# Agent workflow

1. Before implementation, propose the next steps from `plans/extensible architecture.md` and iterate until the user approves.
2. Implement only the approved scope.
3. Update `plans/extensible architecture.md` with current status and remaining gaps.
4. Update `CHANGELOG.md` under `[Unreleased]`.
5. Run relevant tests/checks, then ask the user to review and suggest committing. Do not commit unless asked.

Recommendations: keep PRs small, preserve legacy compatibility until replacement is verified, and avoid new dependencies without discussion.
