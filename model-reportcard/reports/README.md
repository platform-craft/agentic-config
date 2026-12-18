# Model reports

Use the [teacher instructions](../agents/teacher.md) to grade a model on the [task set](../tasks/).
Each row links one run to its evidence.

| Model and revision | Run (UTC) | Task revision | Teacher and graders | Hardware and task reports | One-shot mean / 4 (graded/scheduled) | Agentic mean / 4 (graded/scheduled) | Autonomous one-shot passes | Autonomous agentic approvals | Assisted successes | Status |
|---|---|---|---|---|---|---|---|---|---|---|

## Add a run

1. Create `reports/{model}/` for the first run. Use a new `reports/{model}/{run}/` for each later run.
   For example, use `reports/sample/`, then `reports/sample/20261217-02/`.
   Use only lowercase ASCII letters, digits and internal hyphens. Never use a provider path or overwrite a run.
   Copy only the hardware report and three benchmark files from [the template](_template/) into the run directory.
2. Start a row above and link its [hardware report](_template/hardware-report.md) in the new directory.
   List all planned trials in its schedule before the first dispatch.
   For each trial, copy [task-report.md](_template/task-report.md) and [score-sheet.md](_template/score-sheet.md) together into a new trial subdirectory.
   Use the task name and a repeat number, such as `rust-01`. Link each task report from the schedule.
3. Keep the benchmark files beside the hardware report. The templates indicate no execution.
   Replace them only with verified, sanitized exports from the same configuration. Exclude active content and external resources from HTML.
4. Update the row after each trial. Give counts over scheduled trials in each mode.
   Separate assisted passes from assisted approvals. Use `n/a` for an empty mode.
   Mark the run incomplete for missing trials, missing grades, blocks or infrastructure failures.
   Link reruns separately and keep the original evidence.
5. Average final trial means separately for each mode. Give each graded trial equal weight, including failures.
   Include a trial only if its last dispatch has three valid ballots.
   Show graded and scheduled counts even when the mean is unavailable. Use `n/a` when no trial has a grade.
   Never compare runs with different task revisions or grader rosters.

Keep blocked SRE trials in the scheduled count. Omit sensitive metrics and endpoint details from the index.
Compare SRE grades or means that include SRE only for identical UTC windows and identical authorized, sanitized observation tables.
