# Qwen4-35B-A3B Pi validation baseline

This is a single-judge Pi validation baseline for Qwen4-35B-A3B.
One blind judge compared three deliveries over 17 graded tasks.
The OpenRouter API run is the control with unbounded thinking.
The Strata Q4_K_M run used the Gaming host with a 75% think cap.
The Basalt NVFP4 run used the Legion host with a 75% think cap.
The no-tool SRE task was blocked cleanly and carries no grade.

This baseline is separate from the historical three-grader report cards.
The [Gaming](../qwen4-35b-a3b-gaming/report-card.md) and [Legion](../qwen4-35b-a3b-legion/report-card.md) report cards used Codex, Claude and Antigravity as three independent graders.
This baseline used one judge over randomized A/B/C packets with four binary checks per task.
Do not compare score numbers across the two kinds of report.

## Judge score leaderboard

![Judge score leaderboard with per-task score spread](leaderboard.png)

The table aligns judge score, pass count, token use, time, speed and energy in one view.
The shaded band behind each row shows the spread of per-task scores.
The dot marks the median and the bar marks the middle half of the scores.
The API and Strata runs show `n/a` for energy because the VM meter covers local runs only.

## Quality versus delivery time

![Scatter of quality against total delivery time](frontier.png)

The scatter places each model by total suite minutes on the x axis and score on the y axis.
Bubble size shows total output tokens including reasoning tokens.
Small dots show the four capability dimension subtotals.
The dashed line marks the speed and quality frontier.

Open [the interactive scatter](frontier.html) to filter models and change the x, y and size fields.
The page embeds the same data from `baseline-summary.json` and needs no network access.

## How this was produced

The `render_charts.py` tool in the Pi harness renders both chart styles from `baseline-summary.json`.
Run it with `--svg-only` for the SVG and HTML outputs.
rsvg-convert produced the checked-in PNGs at zoom 2 from the same SVGs.
