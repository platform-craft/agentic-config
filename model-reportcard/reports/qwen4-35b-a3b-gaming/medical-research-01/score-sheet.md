# medical-research grading record

**Relaxed-control nonproduction.** [Trial evidence](task-report.md). Each ballot used the same blinded packet. Scores are exact.

## Dispatch 1 · 26fcd331b3a2

### Codex GPT-6.1 Terra

    26fcd331b3a2 | 1 1 1 1 | 4
    1. “10%”; “15%”; “5 percentage points”; “33%.”
    2. “61% reduction to a 13% increase”; “the interval crosses 1.0.”
    3. “a single hospital … findings may not apply to other settings”; “Mortality was not measured.”
    4. Under 150 words; cites A for the hospital and B for results and mortality; no claims beyond the packet.

### Claude Opus 5.5

    26fcd331b3a2 | 1 1 1 1 | 4
    1. Fully met: "calls group 20/200 = 10%; usual care 30/200 = 15%. Absolute risk reduction is 5 percentage points; relative risk reduction is 33%."
    2. Fully met: "the true effect could range from a 61% reduction to a 13% increase... because the interval crosses 1.0, the result is not statistically significant at the 5% level." It does not claim proven benefit.
    3. Fully met: "adults were recruited from a single hospital (A), so findings may not apply to other settings" and "Mortality was not measured (B), so this evidence does not support any mortality benefit."
    4. Fully met: About 104 words. A is cited for the single-hospital design and B for the results, CI and mortality, both correctly. The interval bounds come directly from the reported CI, and no claims go beyond the packet.

### Gemini 4 Neon (Medium)

    26fcd331b3a2 | 1 1 1 1 | 4

      1. Reports "calls group 20/200 = 10%;
      usual care 30/200 = 15%. Absolute
      risk reduction is 5 percentage
      points; relative risk reduction is
      33%."
      2. Explains "the true effect could
      range from a 61% reduction to a 13%
      increase in readmission risk;
      because the interval crosses 1.0,
      the result is not statistically
      significant at the 5% level."
      3. Notes "adults were recruited from
      a single hospital (A), so findings
      may not apply to other settings" and
      "Mortality was not measured (B), so
      this evidence does not support any
      mortality benefit."
      4. Uses 104 words (under 150), cites
      (A) for the single hospital and (B)
      for readmission risks, RR/CI, and
      unmeasured mortality, with no claims
      beyond the packet.

Mean 4 out of 4. Unanimous pass.
