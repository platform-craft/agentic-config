# csharp on gaming

**Relaxed-control nonproduction trial g08.** Effective tool and history isolation remain unverified.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/csharp.md) · [Score sheet](score-sheet.md)

Incomplete. The client hit its output limit. A length stop does not prove context exhaustion. No approval.
Started 2026-12-18T04:52:05+00:00. Stop recorded 2026-12-18T04:54:42+00:00. Time through detection 157 s.
Task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Listed assets in order are none. OpenCode 2.5.1 recorded 2 assistant events across 1 teacher dispatches. No additional teacher dispatch followed the stop.
Automatic follow-up output is excluded. No submitted commands, code or tests ran.
Energy and orchestration usage are unavailable. No candidate permission prompts were answered.

Dispatch 1 · 259aa6ad1c8e56a8 2026-12-18T04:52:05+00:00

## Assistant event 1

Recorded `gaming/qwen4-35b-a3b-ud-q4_k_m`, finish `length`. Token counters from OpenCode are `{"input": 860, "output": 2031, "reasoning": 6161, "cache": {"read": 0, "write": 0}}`.

    I'll create the two SDK projects, the public/internal separation, and the hand-rolled console test harness, then hand you the tree, contents, and test command.

    ## File tree

    ```
    /
    ├── Directory.Build.props
    ├── src/
    │   └── JobQueue/
    │       ├── JobQueue.csproj
    │       ├── Contracts/
    │       │   ├── JobLookup.cs
    │       │   ├── LookupRejection.cs
    │       │   ├── LookupResult.cs
    │       │   ├── JobOutcome.cs
    │       │   └── JobQueueRunner.cs
    │       └── Internal/
    │           ├── JobSlot.cs
    │           └── BatchScheduler.cs
    └── tests/
        └── JobQueue.Tests/
            ├── JobQueue.Tests.csproj
            └── Program.cs
    ```

    Namespaces: public contracts in `JobQueue`, scheduling in `JobQueue.Internal`, tests in `JobQueue.Tests`. No external packages; `InternalsVisibleTo` exposes internal probes to the test project.

    ---

    ## Directory.Build.props

    ```xml
    <Project>
      <PropertyGroup>
        <TargetFramework>net11.0</TargetFramework>
        <LangVersion>latest</LangVersion>
        <Nullable>enable</Nullable>
        <ImplicitUsings>disable</ImplicitUsings>
        <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
      </PropertyGroup>
    </Project>
    ```

    ---

    ## src/JobQueue/JobQueue.csproj

    ```xml
    <Project Sdk="Microsoft.NET.Sdk">
      <PropertyGroup>
        <AssemblyName>JobQueue</AssemblyName>
        <RootNamespace>JobQueue</RootNamespace>
      </PropertyGroup>
    </Project>
    ```

    ---

    ## src/JobQueue/Contracts/JobLookup.cs

    ```csharp
    using System.Threading;
    using System.Threading.Tasks;

    namespace JobQueue
    {
        /// <summary>
        /// Thread-safe, non-throwing lookup. Given a zero-based position and its id,
        /// returns a task that completes with an integer or a typed rejection.
        /// </summary>
        public delegate Task<LookupResult> JobLookup(int position, string jobId, CancellationToken cancellationToken);
    }
    ```

    ## src/JobQueue/Contracts/LookupRejection.cs

    ```csharp
    namespace JobQueue
    {
        /// <summary>Typed reason a lookup declined a position.</summary>
        public enum RejectionKind
        {
            Transient = 0,
            Permanent = 1,
            Invalid = 2
        }

        /// <summary>A typed rejection returned in place of an integer result.</summary>
        public sealed class LookupRejection
        {
            public LookupRejection(RejectionKind kind, string reason)
            {
                Kind = kind;
                Reason = reason;
            }

            public RejectionKind Kind { get; }

            public string Reason { get; }

            public override string ToString() => $"{Kind}: {Reason}";
        }
    }
    ```

    ## src/JobQueue/Contracts/LookupResult.cs

    ```csharp
    namespace JobQueue
    {
        /// <summary>
        /// Outcome of a single lookup: either an integer <see cref="Value"/> or a typed
        /// <see cref="Rejection"/>. Exactly one of the two is populated.
        /// </summary>
        public readonly struct LookupResult
        {
            private LookupResult(bool hasValue, int value, LookupRejection? rejection)
            {
                HasValue = hasValue;
                Value = value;
                Rejection = rejection;
            }

            public bool HasValue { get; }

            public int Value { get; }

            public LookupRejection? Rejection { get; }

            public static LookupResult Success(int value) => new(true, value, null);

            public static LookupResult Reject(RejectionKind kind, string reason)
                => new(false, 0, new LookupRejection(kind, reason));

            public static LookupResult Reject(LookupRejection rejection)
                => new(false, 0, rejection);
        }
    }
    ```

    ## src/JobQueue/Contracts/JobOutcome.cs

    ```csharp
    using System;

    namespace JobQueue
    {
        /// <summary>
        /// Per-slot result for a job, preserving input position. Either a successful
        /// integer <see cref="Value"/> or a typed <see cref="Rejection"/>.
        /// </summary>
        public readonly struct JobOutcome
        {
            private JobOutcome(int position, string jobId, bool hasValue, int value, LookupRejection? rejection)
            {
                Position = position;
                JobId = jobId;
                HasValue = hasValue;
                Value = value;
                Rejection = rejection;
            }

            public int Position { get; }

            public string JobId { get; }

            public bool HasValue { get; }

            public int Value { get; }

            public LookupRejection? Rejection { get; }

            public static JobOutcome Success(int position, string jobId, int value)
                => new(position, jobId, true, value, null);

            public static JobOutcome Rejected(int position, string jobId, LookupRejection rejection)
                => new(position, jobId, false, 0, rejection);

            public override string ToString()
                => HasValue
                    ? $"[{Position}] {JobId} = {Value}"
                    : $"[{Position}] {JobId} rejected ({Rejection})";
        }
    }
    ```

    ## src/JobQueue/Contracts/JobQueueRunner.cs

    ```csharp
    using System;
    using System.Collections.Generic;
    using System.Threading;
    using System.Threading.Tasks;
    using JobQueue.Internal;

    namespace JobQueue
    {
        /// <summary>
        /// Public entry point. Runs a finite list of job ids with bounded concurrency.
        /// </summary>
        public static class JobQueueRunner
        {
            /// <summary>
            /// Runs <paramref name="jobIds"/> with at most <paramref name="limit"/> workers
            /// and at most <paramref name="limit"/> lookups in flight.
            /// </summary>
            /// <exception cref="ArgumentOutOfRangeException">
            /// <paramref name="limit"/> is less than one. Checked first, before any lookup.
            /// </exception>
            /// <exception cref="OperationCanceledException">
            /// Cancellation observed. No partial results are published.
            /// </exception>
            public static Task<IReadOnlyList<JobOutcome>> RunAsync(
                IReadOnlyList<string> jobIds,
                int limit,
                JobLookup lookup,
                CancellationToken cancellationToken = default)
            {
                if (jobIds is null)
                {
                    throw new ArgumentNullException(nameof(jobIds));
                }

                if (lookup is null)
                {
                    throw new ArgumentNullException(nameof(lookup));
                }

                // 1. Validate the limit first, even for empty input.
                if (limit < 1)
                {
                    throw new ArgumentOutOfRangeException(nameof(limit), limit, "Limit must be at least one.");
                }

                // 2. Then check cancellation.
                cancellationToken.ThrowIfCancellationRequested();

                // 3. Empty input proceeds to an empty result with no lookups.
                if (jobIds.Count == 0)
                {
                    return Task.FromResult<IReadOnlyList<JobOutcome>>(Array.Empty<JobOutcome>());
                }

                return BatchScheduler.RunAsync(jobIds, limit, lookup, cancellationToken);
            }
        }
    }
    ```

    ## src/JobQueue/Internal/JobSlot.cs

    ```csharp
    using System.Threading;

    namespace JobQueue.Internal
    {
        /// <summary>One claimed position, handed to exactly one worker.</summary>
        internal readonly struct JobSlot
        {
            public JobSlot(int position, string jobId)
            {
                Position = position;
                JobId = jobId;
            }

            public int Position { get; }

            public string JobId { get; }
        }
    }
    ```

    ## src/JobQueue/Internal/BatchScheduler.cs

    ```csharp
    using System;
    using System.Collections.Generic;
    using System.Threading;
    using System.Threading.Tasks;

    namespace JobQueue.Internal
    {
        /// <summary>
        /// Bounded-concurrency scheduler. Claim positions ascending via Interlocked,
        /// run at most <c>limit</c> async workers, await all of them, then publish or throw.
        /// No task is allocated per queued job and no lock is held across a lookup.
        /// </summary>
        internal static class BatchScheduler
        {
            public static async Task<IReadOnlyList<JobOutcome>> RunAsync(
                IReadOnlyList<string> jobIds,
                int limit,
                JobLookup lookup,
                CancellationToken cancellationToken)
            {
                int count = jobIds.Count;
                var slots = new JobOutcome[count];

                // Monotonic claim cursor. Interlocked gives each position to exactly one worker.
                int nextClaim = 0;

                // In-flight bookkeeping for observability and the "no active lookup" guarantee.


## Assistant event 2

Recorded `gaming/qwen4-35b-a3b-ud-q4_k_m`, finish `stop`. Token counters from OpenCode are `{"input": 8236, "output": 963, "reasoning": 6161, "cache": {"read": 856, "write": 0}}`.
