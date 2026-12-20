# C# feature DAG task

Dimension: agentic-flow

## Candidate

You are given a small .NET 10 console project with zero package references. The public smoke test passes, but three interacting defects remain in the feature-activation DAG and its bounded-channel stage runner.

1. Order resolution is unsafe. `ActivationPipeline.ResolveOrder()` throws a bare `InvalidOperationException` on a hard dependency cycle. Return an `OrderResult` instead: its `Diagnostics` must contain one `Diagnostic` with `Kind == DiagnosticKind.Cycle` whose `Path` names the cycle nodes in traversal order and repeats the first node at the end. Also, an absent `SoftDependsOn` target is optional and must be ignored. Only absent `HardDependsOn` targets produce `DiagnosticKind.MissingHardDependency`. Keep the existing alphabetical tie-break and the topological order.

2. Sealing drops diagnostics. `ActivationPipeline.Seal(DiagnosticMode.Aggregated)` returns on the first duplicate feature name or the first missing hard dependency. In aggregated mode, collect every duplicate-name and missing-hard-dependency diagnostic across all registered features before returning. In first mode, keep returning at the first error. Each diagnostic must name the feature that caused it.

3. Cancellation and producer failures leak or hang. `ActivationPipeline.VerifyAsync` must dispose already-constructed `IDisposable` features in reverse construction order when the token cancels, then rethrow the `OperationCanceledException`. Separately, `StageRunner.RunBoundedAsync` starts producers through a bounded channel but never completes the channel writer when a producer throws. Add completion in a `finally` block so the awaiting consumer terminates and observes the producer error. A clean run must keep returning all produced values in source order.

Keep the public API, file layout, and type names. Change only workspace source files. Run `bash run_tests.sh` to check your work. Do not add packages or network access.

## Grading

- A hard cycle yields a typed diagnostic with the full cycle path, and absent soft dependencies are ignored.
- Aggregated sealing reports every duplicate name and every missing hard dependency.
- Verify cancellation disposes constructed features in reverse order.
- A failed bounded-channel producer completes the writer so the consumer observes the error.
- A clean activation of a three-feature chain keeps the dependency order.
