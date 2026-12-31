## Opt-in stages

`.agentic/agentic.toml` turns on optional stages. The default is off.

```toml
[pipeline]
performance = true        # performance-reviewer after adversarial review, before security
ponytail = true           # ponytail-auditor on plan and diff when enabled

[review]
cross_harness = "codex"   # review-defender and security-reviewer run in a codex peer via Herdr
```

**Pull request approval**: `[review.pull_request]` turns on peer approval on the host. Its rules are in the section of that name.

**Performance review**: when on, every feature runs it on the diff after adversarial review ends. Findings go through `review-defender` and judging. An authorized remediation returns to `implementer`. It triggers affected adversarial and performance rechecks before security. Security review then sees the final diff.

**Ponytail audit**: when on, every feature runs `ponytail-auditor` twice: on the architect's plan before the design gate, and on the reviewed diff before security review. Findings go through principal judging. An authorized simplification returns to `architect` for the design pass or to `implementer` for the diff pass and triggers affected rechecks before security. Security review then sees the final diff.

**Review independence**: each review gate should use a model family different from the stage it checks. A same-family gate inherits that stage's blind spots. The rule applies when the harness or `cross_harness` offers another family. The default is a subagent in the principal's own harness.

Every review report records its actual harness, session, model, and model family. It writes `unknown` for a value the runtime does not give. A configured role name never proves identity or independence. When `review-defender` shares a family with the review role whose findings it checks (`reviewer`, `performance-reviewer`, or `security-reviewer`), its report states `independence: same-family`. This holds with `cross_harness` too. The principal carries the record into judging.

With `cross_harness` set, the principal runs `review-defender` (and the security reviewer) as a peer in another harness through Herdr:

1. Split a pane and start the peer.
   - `herdr pane split --current --direction right --cwd <worktree>` prints the new pane id.
   - Then start the peer with `herdr agent start <task>-<role> --kind <harness> --pane <id> -- <harness flags>`.
   - Use the harness's most restrictive approval mode that still lets the peer write its report. For example, use `--permission-mode manual` for Claude Code. For Codex, use `--sandbox workspace-write --ask-for-approval on-request`.
2. Write the dispatch to `dispatch-<role>.md` in the iteration directory. Then send the prompt.
   - Send `herdr agent prompt <task>-<role> "Read and follow the dispatch at '<absolute path of dispatch-<role>.md>'." --wait --timeout <ms>`.
   - The prompt is a fixed sentence and the single-quoted path, with no other interpolated text. Fixed text keeps other text out of the prompt.
   - The dispatch file names the role file, the configuration levels, and the iteration directory. It names every input artifact by absolute path and gives the report path to write.
   - `agent_prompt_stalled` does not prove the prompt was never delivered. Never resend it blindly, because a blind resend can deliver it twice. Inspect with `herdr agent get <task>-<role>` and `herdr agent read <task>-<role>`. Bring an unclear state to the user.
   - `agent_blocked` means a permission prompt is pending. Read its pane and handle it as a watchdog stop. The principal never approves a peer's permission prompt. It brings the prompt to the user, as the director does with a forbidden stop.
3. Run `herdr agent wait <task>-<role> --timeout <ms>`. It returns on idle, done, or blocked.
4. Read the report at the path you named.
5. Run `herdr pane close <id>` when the stage settles.

The peer gets the same inputs a subagent would. Its report records its identity as above.

**Launch commands**: `[director] launch` in `.agentic/agentic.toml` maps a Herdr agent kind to the arguments that start it, as tokens. For example, `codex = ["--sandbox", "workspace-write", "--ask-for-approval", "on-request"]`. The listed arguments replace `<harness flags>` in step 1. They must still set the approval mode step 1 requires. The director starts a principal, and the principal starts a peer, of a listed kind only with its listed arguments, through Herdr. A peer of **Pull request approval** starts as that section says, with its own `args`.

`[review] cross_harness` names an agent kind. Its `[director] launch` entry, if any, starts the peer. With no entry for a kind, step 1 applies unchanged. Only the tracked file sets `[director] launch`. A local file can remove an entry, never add or change one. A local file then cannot widen what an agent starts.
