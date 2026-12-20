# Fleet benchmark report

This report records one Pi run over 17 completed models.
Seven runs used Radiance, eight used OpenRouter controls, and two used local weights.
The eight OpenRouter controls cost $0.916 in total.
Strata used Q4_K_M and Basalt used NVFP4.

![Leaderboard for the 17-model fleet](leaderboard.png)

![Two-panel log scatter for the 17-model fleet](frontier.png)

The static scatter has two panels.
The first panel compares score with suite minutes.
The second panel compares score with output tokens.
Both panels use log ticks on the x axis.
Numbered bubbles match the legend under the panels.
Open the [interactive frontier](frontier.html) to filter by effort and axis.

The [summary data](fleet-summary.json) holds every score and run detail.

## Failed loads

Four loads did not reach grading.
`swift1.5-flash-next` timed out after 900.7 seconds with HTTP 503.
`qwen4-card2`, `qwen4-iq6r-mtp-ple8`, and `qwen3.8-flash-next-uncensored` were unsupported.
`glm5.3-flash` loaded, then ran out of memory after task 1.
It scored 25.0% in 206.8 minutes and stays in the leaderboard.
