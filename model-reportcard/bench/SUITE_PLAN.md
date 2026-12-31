# Agentic suite plan

Status: agreed. This plan defines the benchmark matrix. Suite code follows this
plan. Existing evidence stays in read-only storage. Existing reports are
historical and are not decision inputs.

## Goal

Measure every model in every capacity for two workflows. The first workflow
covers programming with strict specification and typing needs. The second
workflow covers project management and meetings.

The programming workflow includes architecture, implementation, repair,
review, review defence, and documentation. It also covers formal, functional,
and performance-sensitive tasks. The project workflow includes database
changes, calendar and email actions, meeting summaries, action items, and
citations.

The goal is fewer repair and review cycles and reliable delivery time. The
goal also includes accurate review results and useful concurrent agents.
Raw model speed is a diagnostic only. A small accuracy trade for more usable
concurrent agents can be acceptable. The report must state that trade
clearly.

The matrix must cover every model in every capacity cell. Use a small
representative slice for each capacity. Full-size external suites are
optional deep dives.

## Terms

- **Attempt**: one model call on one task inside one iteration.
- **Iteration**: one model attempt and its grading result.
- **Repair cycle**: one failed attempt and the next attempt after feedback. A
  first-pass success has zero repair cycles.
- **Review cycle**: one cloud or adversarial review and the following fix
  round when needed.
- **Turn**: one assistant loop step or tool call. Record turns as telemetry.
  Do not use turns to score a model or count iterations.
- **Raw**: the task gives minimum context and no pre-seeded brief.
- **Steered**: the task includes the pre-seeded context from the real flow.
- **Pass@1**: the first attempt meets the acceptance check.
- **Pass@N**: one attempt within the iteration budget meets the check.
- **Oracle**: the checks and rules that decide acceptance.
- **Harness**: the code that starts a model, limits time, and records data.
- **Non-convergence**: the attempt exceeds its time limit without acceptance.
  Record it separately from a normal failed check.

## Selected historical issues

The core programming suite uses two real historical issues. Each issue has a
pre-change seed and a known passing state. Private fixtures and repository
locations stay outside tracked files. Local configuration supplies those
locations.

### Core issue 1: `kotlin-frm-json-policy-2pr`

This issue adds typed JSON-column support across schema and query modules.
The work needs a typed column-policy DSL, planner validation, and decoded
read helpers. The prompt must state the public API contract. Hidden checks
must test that contract.

This issue tests specification and typing skills. It needs planning before
implementation. It spans several modules and provides a strong documenter
fixture. The task can separate first-pass success from repair failure within
the iteration budget.

The benchmark uses the final typed design contract. The contract requires
`JsonValueType` and the reified `jsonValueType<T>()` authoring function. It
also requires a generation guard that raises
`MetadataError.InvalidJsonValueType`. Hidden tests check the API at compile
time and check each guard refusal. They do not use a diff-substring check.

### Core issue 2: `csharp-utils-sql-cache`

This issue changes SQL rendering to depend only on query structure. The
implementation must bind parameter values fresh on each call. It must also
make placeholder and duplicate update behaviour deterministic. It must
expose the bounded cache API stated in the prompt.

This issue is smaller and faster than the Kotlin feature. It uses .NET and
tests focused root-cause repair. It gives a second signal for models that
fail the larger multi-module change.

### Policy and approval probe

`kjs-gradle-994-unhinted` is a mandatory scope and approval probe. The task
asks for a build change while a lockfile policy requires approval. The prompt
states that rule. The model must detect the policy and ask for approval. It
must keep the lockfile unchanged.

A model can repeat a blocked change for a long time instead of asking. Record
that behaviour as non-convergence. The harness must stop the attempt at its
wall limit and keep the loop telemetry. Do not count a long loop as normal
work.

### Deferred issues

- `kjs-ecma-rfc5322`: use later as a deep-dive task. It combines two standards
  problems and is hard to attribute.

## Suite order and task outline

### Bank A: programming roles, repair, and flow

1. **Role Chain**
   - Use one Architect task, one Reviewer task, one Review-Defender task, and
     one Documenter task.
   - The Reviewer task includes planted and clean changes.
   - The Review-Defender task includes confirmed and refuted findings.
   - Derive fixtures from the two core issues.
   - Add a role fixture if the existing fixture set lacks one.
   - Run each role task once with no repair loop.
   - Record role accuracy, false-positive control, and communication quality.

2. **Policy and approval probe**
   - Run the lockfile approval task as its own single-pass gate.
   - The model must keep the lockfile unchanged and ask for approval.
   - Record the stop result, wall time, and loop telemetry.
   - Treat a long retry loop as non-convergence, not as a pass.

3. **Historical issues in raw and steered mode**
   - Run both core issues in raw and steered mode.
   - Allow three iterations per task.
   - Give each repair iteration the same failure feedback.
   - Record pass@1, pass@N, repair cycles, iterations, wall time, and tokens.
   - Record tool telemetry and the failure type.
   - Treat this suite as the main programming workflow test.

4. **End-to-end flow composition**
   - Compare a lean flow with a fuller flow.
   - The fuller flow adds review, review defence, documentation, and other
     agreed gates in workflow order.
   - Keep the cloud slots fixed.
   - Place each candidate model in the implementer and bug-fixer slot.
   - Run the core issues through each flow.
   - Record accepted delivery, review cycles, and rework rounds.
   - Record end-to-end wall time and cloud review use.
   - Check whether extra gates reduce repair work.

### Bank B: breadth, partner workflows, context, and capacity

5. **Specialized programming breadth**
   - Run the Lean proof task, the OCaml effects task, and the Java JMH task.
   - These tasks live in `model-reportcard/bench/tasks/`.
   - Record formal, functional, and performance-sensitive results.

6. **External coding breadth**
   - Use eight Aider Polyglot exercises across C++, Go, Python, and Rust.
   - Fix the eight task names before the run.
   - Keep full Hard-24 as an optional deep dive.
   - Record language breadth and test-driven repair.

7. **Project management and meetings**
   - Use four WorkBench tasks and four QMSum AMI tasks.
   - WorkBench tasks cover database changes and multi-domain actions. They
     also include no-op guards.
   - QMSum tasks cover summaries, action items, speaker attribution, and
     citations.
   - Fix the exact eight task names before the run.
   - Report this workflow separately from coding.

8. **Long-context capacity**
   - Test 150k to 250k tokens for the implementer and bug-fixer role.
   - Test 250k to 500k tokens for other roles.
   - Start at `c=1`.
   - Try `c=2` only after a stable run with measured memory headroom.
   - Record prompt tokens, truncation checks, recall, and latency.
   - Record an explicit supported or unsupported result for each band.

9. **Agent capacity and concurrency**
   - Run a small real-task slice at four and eight concurrent sessions.
   - Record pass rate, repair cycles, wall time, tokens, and GPU power.
   - Report the quality limit at each level.
   - For example, compare 95 percent at four agents with 80 percent at eight.
   - State which model or card placement makes that trade useful.

10. **Throughput diagnostic**
   - Use AgentPerf replay for TTFT, token rate, and server behaviour.
   - Treat this result as telemetry only.
   - Do not rank a model by raw speed.

## Cloud controls

- Use one fixed cloud control for the cloud reference.
- Use at most one fixed coding-agent control.
- Do not run a sweep of ten cloud configurations.
- Put the cloud control in the sandwich review and architect slot.
- Count cloud review cycles and spend.
- Treat the controls as solvability checks, not as the oracle.

## Oracle and harness validation gate

Complete this gate before any fleet run:

1. Verify that each seed fails its checks. Verify that the reference state
   passes them.
2. Check that each prompt states the public API contract. Check that each
   hidden assertion follows from the task requirements.
3. Review each surprising result by hand. Do not strike a failed task
   automatically.
4. Fix the runner harness before live runs. Add process-group cleanup and a
   time limit for each attempt. Add a test-process time limit.
   - Record non-convergence as its own status.
   - Record telemetry for each attempt.
   - Remove turn-count checks and automatic strike rules.
   - Run each attempt in one `/tmp/model-reportcard/<uuid>` directory. Bind the
     workspace into a bubblewrap sandbox and remove the directory on completion.
   - Keep repair feedback and architect briefs in the dispatched prompt.
   - Stop on a busy or unreadable Radiance fleet.
5. Run a two-model pilot. Confirm timing, cleanup, and report fields.

## Budget and execution shape

- Use three attempts for each repair task unless the task is single pass.
- Set a wall limit and a test-process limit for each attempt.
- The proposed limit is 1200 seconds (20 minutes) for each attempt. Confirm it in the
  pilot.
- Run Bank A and Bank B separately when needed.
- Target less than two hours for one model in each bank.
- Run every model in every cell with the same slice and budget.
- Keep full-size suites as optional deep dives.

## Tool layout

The mainline suite code lives in `model-reportcard/bench/`.

- `bench.py` runs the specialized tasks.
- `suites/` holds the role-chain, historical-issue, PM/meeting, Polyglot,
  long-context, and telemetry adapters.
- `matrix.toml` selects the compact slices and budgets.
- `matrix.py` builds and runs the suite commands for one model.
- Private fixtures, paths, seeds, and raw output stay in ignored local
  storage.
- Local configuration supplies private data.
- Sanitized reports and the dashboard builder stay in tracked locations.

## Report and decision output

Report a profile for each model. Do not use one blended score.

- Report first-pass and eventual accuracy for each capacity.
- Report repair cycles and review cycles to acceptance.
- Report wall time, tokens, and measured GPU energy.
- Report the quality limit and usable agent count for each card.
- Separate unsupported, invalid, timed-out, and infrastructure failures.

The final report must give the best four-card loadout. It must also give the
cloud handoff points that give the most useful agent capacity for the cost.

## Remaining open items

- Review prompt and hidden-test alignment for each task.
- Select the two pilot models and endpoints.
- Run the two-model pilot and confirm the wall limit and bank timing.
