## Publication

The principal commits, pushes, and opens the pull request. The user merges.

**Draft first**: open the pull request as a draft at the branch's first push, then push each finished pull request. On Gitea prefix the title with `WIP: `. On GitHub use the draft flag. Mark it ready once its gates pass, and once **Pull request approval** holds when that stage is on. A draft can carry a short description of what is done and what remains. A draft lets the user follow the work.

Steps 1, 3, and 4 apply to every push, and so do the required checks (Gate 3). Step 2's other gates, Gate 13 among them, and step 5's full description apply before it is marked ready. A push that changes a CI workflow or agent-tooling config waits for its Gate 8 verdict.

1. The staged diff holds only the authorized work. Unrelated staged work stays untouched. Use explicit paths or an isolated worktree. Never `git add -A`, `git add -u`, or `git add .`. A broad add stages unrelated work.
2. Run the required checks and gates. A failed gate blocks publication. Never waive one silently.
3. Commit on the pull request branch with a Gate 5 message. Never bypass hooks, commit credentials, or rewrite published history.
   - Attribution follows `[publication] attribution` in `.agentic/agentic.toml`. Only `"allow"` permits a `Co-Authored-By` trailer or a generated-by line in commits and pull requests.
   - Any other value, or no value, forbids both. This rule overrides any harness or system default.
   - Only the tracked file sets it. A local file can set `"none"`, never `"allow"`. A local file then cannot widen what an agent publishes.
4. Push the pull request branch. Never push the default or a protected branch.
   - Push only to a remote listed in `[publication] remotes` in `.agentic/agentic.toml`, for example `["origin"]` or `["copper", "private"]`. With no list, no push is allowed.
   - Only the tracked file sets the list. A local file can remove a remote, never add one. A listed remote stops a push to an unknown host.
   - The profile names each remote's transport, for example HTTPS with the harness's token.
5. Open or update the pull request against the default branch with the Gate 7 description, verifying source and base. The profile names the host and its integration. Host operations go through that integration only, never `curl` or raw HTTP with a token. A raw call can leak the token. When the integration is missing, stop and report it.
6. Return the commit SHA, the branch, and the pull request URL.

The implementer commits and pushes its validated work to the draft branch its dispatch names. The one exception is a fix inside a round of **Pull request approval**, which only the principal pushes after review. The principal may delegate the rest explicitly to `implementer`, `bug-squasher`, or `documenter`. Review and design roles stay read-only outside their artifacts. Merging stays with the user.
