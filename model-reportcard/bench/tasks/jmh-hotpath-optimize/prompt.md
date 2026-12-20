# JMH hot path optimization task

Dimension: performance engineering

## Candidate

You are given a Java 21 project with an event matching utility. The method
`bench.EventMatcher.matchAll` returns one count per rule: the number of events
whose type equals the rule type and whose attributes satisfy every constraint
in the rule. A missing attribute never matches. The seed builds, its public
smoke test passes, and the implementation is functionally correct. It is far
too slow for the target hot path.

Your job is to make `matchAll` substantially faster without changing its
observable results or its public signature.

Required behavior:

- Keep the classes `bench.Event`, `bench.Rule`, and `bench.EventMatcher` and
  the exact signature of `EventMatcher.matchAll`. Keep the file layout and the
  build command unchanged.
- Produce exactly the same counts as the current implementation for every
  input, including empty event lists, rules with missing attributes, and rules
  with more constraints than an event has attributes.
- The JMH 1.37 jars are on `$JMH_CLASSPATH`. A real JMH run compares your
  implementation with a correct but slow baseline on a small data set and a
  larger data set. Your implementation must be at least 2.5 times faster than
  that baseline on both data sets.
- Do not add dependencies, packages, build tools, or network access. Do not
  edit the hidden benchmark sources. Change only workspace source files.
- Run the build command to confirm the project still compiles and the public
  smoke test passes.

Observed symptoms: matching is correct on every data set that was tried, but
profiling shows the matcher spends most of its time rebuilding matching
machinery instead of comparing values. Throughput is well below the target on
both a small event stream and a larger one.

## Grading

- Four equivalence checks compare results with an independent oracle on empty,
  small, large, and missing-attribute inputs.
- One JMH check requires at least 2.5x speedup on the small data set.
- One JMH check requires at least 2.5x speedup on the larger data set.
