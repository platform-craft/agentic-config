# Decision backlog

One line per deferred idea, with the condition that activates it.

- Use `rulesync generate` for the harness wrappers instead of building an agent-sync generator; activate when the agent-sync slice is briefed.
- Fold the kjs and kotlin-frm flake bumps into the shared weekly workflow; activate when the upstream-sources workflow runs in one consumer.
- Clean up merged automation branches (git-trim, or Gitea's delete-branch-after-merge setting); activate when a stale reserved branch blocks a weekly bump.
- Add plugins beyond Herdr and ponytail to the common set; activate on a user request naming the plugin.
- Add a CI check that runs `rulesync install --frozen`. It restores edited fetched files and fails on a missing or incomplete lock or a hash mismatch. Activate it when a fetched copy is found edited or out of step with the lock.
- Amend `.agentic/profile.md` to allow pinned rulesync as sync and CI tooling outside the standard-library Python rule; activate when the upstream-sources record is accepted.
- Add a token-handling rule that keeps harness tokens out of agent reach. Activate it when the Gitea MCP proxy is briefed or a token leaks.
