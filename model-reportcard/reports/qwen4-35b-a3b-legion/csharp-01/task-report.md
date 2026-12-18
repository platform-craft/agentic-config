# csharp on legion

**Relaxed-control nonproduction trial l08.** Effective tool and history isolation remain unverified.

[Hardware and settings](../hardware-report.md) · [Task](../../../tasks/csharp.md) · [Score sheet](score-sheet.md)

Incomplete. The client hit its output limit. A length stop does not prove context exhaustion. No approval.
Started 2026-12-18T05:26:22+00:00. Stop recorded 2026-12-18T05:29:30+00:00. Time through detection 188 s.
Task tree `f4cd92cbcd180dc8bfac858e286ddea1162eeecb`. Listed assets in order are none. OpenCode 2.5.1 recorded 2 assistant events across 1 teacher dispatches. No additional teacher dispatch followed the stop.
Automatic follow-up output is excluded. No submitted commands, code or tests ran.
Energy and orchestration usage are unavailable. No candidate permission prompts were answered.

Dispatch 1 · bb89de4829f64741 2026-12-18T05:26:22+00:00

## Assistant event 1

Recorded `legion/Qwen4-35B-A3B`, finish `length`. Token counters from OpenCode are `{"input": 849, "output": 2048, "reasoning": 6144, "cache": {"read": 0, "write": 0}}`.

    Below is a complete, buildable solution targeting **net11.0 only**, with no NuGet packages: a library (`JobBatch.Core`) whose public contracts are isolated from its internal scheduler, plus a console test project (`JobBatch.Tests`) with a built-in assertion harness and synchronization-signal tests (no sleeps, bounded waits).

    ## File tree

    ```text
    .
    ├── JobBatch.sln
    ├── src/
    │   └── JobBatch.Core/
    │       ├── JobBatch.Core.csproj
    │       ├── Contracts/
    │       │   ├── JobBatchRunner.cs
    │       │   ├── JobLookup.cs
    │       │   ├── JobOutcome.cs
    │       │   └── JobRejection.cs
    │       └── Scheduling/
    │           └── JobBatchScheduler.cs
    └── tests/
        └── JobBatch.Tests/
            ├── JobBatch.Tests.csproj
            ├── Program.cs
            ├── Support/
            │   ├── MiniAssert.cs
            │   └── TestHarness.cs
            └── Tests/
                └── BatchRunnerTests.cs
    ```

    ## Solution

    ### `JobBatch.sln`
    ```text
    Microsoft Visual Studio Solution File, Format Version 12.00
    # Visual Studio Version 17
    VisualStudioVersion = 17.0.31903.59
    MinimumVisualStudioVersion = 10.0.40219.1
    Project("{9A19103F-16F7-4668-BE54-9A1E7A4F7556}") = "JobBatch.Core", "src\JobBatch.Core\JobBatch.Core.csproj", "{11111111-1111-1111-1111-111111111111}"
    EndProject
    Project("{9A19103F-16F7-4668-BE54-9A1E7A4F7556}") = "JobBatch.Tests", "tests\JobBatch.Tests\JobBatch.Tests.csproj", "{22222222-2222-2222-2222-222222222222}"
    EndProject
    Global
    	GlobalSection(SolutionConfigurationPlatforms) = preSolution
    		Debug|Any CPU = Debug|Any CPU
    		Release|Any CPU = Release|Any CPU
    	EndGlobalSection
    	GlobalSection(ProjectConfigurationPlatforms) = postSolution
    		{11111111-1111-1111-1111-111111111111}.Debug|Any CPU.ActiveCfg = Debug|Any CPU
    		{11111111-1111-1111-1111-111111111111}.Debug|Any CPU.Build.0 = Debug|Any CPU
    		{11111111-1111-1111-1111-111111111111}.Release|Any CPU.ActiveCfg = Release|Any CPU
    		{11111111-1111-1111-1111-111111111111}.Release|Any CPU.Build.0 = Release|Any CPU
    		{22222222-2222-2222-2222-222222222222}.Debug|Any CPU.ActiveCfg = Debug|Any CPU
    		{22222222-2222-2222-2222-222222222222}.Debug|Any CPU.Build.0 = Debug|Any CPU
    		{22222222-2222-2222-2222-222222222222}.Release|Any CPU.ActiveCfg = Release|Any CPU
    		{22222222-2222-2222-2222-222222222222}.Release|Any CPU.Build.0 = Release|Any CPU
    	EndGlobalSection
    	GlobalSection(SolutionProperties) = preSolution
    		HideSolutionNode = FALSE
    	EndGlobalSection
    EndGlobal
    ```

    ## Library project

    ### `src/JobBatch.Core/JobBatch.Core.csproj`
    ```xml
    <Project Sdk="Microsoft.NET.Sdk">

      <PropertyGroup>
        <TargetFramework>net11.0</TargetFramework>
        <ImplicitUsings>enable</ImplicitUsings>
        <Nullable>enable</Nullable>
        <RootNamespace>JobBatch.Core</RootNamespace>
      </PropertyGroup>

    </Project>
    ```

    ### `src/JobBatch.Core/Contracts/JobLookup.cs`
    ```csharp
    namespace JobBatch.Core.Contracts;

    /// <summary>
    /// Thread-safe asynchronous lookup for one queued job.
    /// </summary>
    /// <param name="position">Zero-based position of the job in the input list.</param>
    /// <param name="jobId">Job ID associated with <paramref name="position"/>.</param>
    /// <returns>A task that completes with either an integer result or a typed rejection.</returns>
    /// <remarks>
    /// Implementations must always finish without throwing. Rejections should be returned as
    /// <see cref="JobOutcome.Reject"/> values instead of surfaced through exceptions.
    /// </remarks>
    public delegate Task<JobOutcome> JobLookup(int position, string jobId);
    ```

    ### `src/JobBatch.Core/Contracts/JobRejection.cs`
    ```csharp
    namespace JobBatch.Core.Contracts;

    /// <summary>
    /// Typed rejection returned by a job lookup.
    /// </summary>
    /// <param name="Reason">Stable reason describing why the lookup rejected.</param>
    public readonly record struct JobRejection(string Reason);
    ```

    ### `src/JobBatch.Core/Contracts/JobOutcome.cs`
    ```csharp
    namespace JobBatch.Core.Contracts;

    /// <summary>
    /// Result produced by a single job lookup.
    /// </summary>
    public readonly struct JobOutcome
    {
        private readonly int? _value;
        private readonly JobRejection? _rejection;

        private JobOutcome(int value)
        {
            _value = value;
            _rejection = null;
        }

        private JobOutcome(JobRejection rejection)
        {
            _value = null;
            _rejection = rejection;
        }

        public bool IsSuccess { get; private init; }

        public int Value => IsSuccess
            ? _value ?? throw new InvalidOperationException("Successful outcome is missing its value.")
            : throw new InvalidOperationException("Successful outcome is missing its value.");

        public JobRejection Rejection => IsSuccess
            ? throw new InvalidOperationException("Rejected outcome is missing its rejection.")
            : _rejection ?? throw new InvalidOperationException("Rejected outcome is missing its rejection.");

        public static JobOutcome Success(int value) => new(value) { IsSuccess = true };

        public static JobOutcome Reject(JobRejection rejection) => new(rejection) { IsSuccess = false };
    }
    ```

    ### `src/JobBatch.Core/Contracts/JobBatchRunner.cs`
    ```csharp
    using System.Threading;
    using System.Threading.Tasks;

    namespace JobBatch.Core.Contracts;

    /// <summary>
    /// Public entry point for running a finite batch of jobs.
    /// </summary>
    public static class JobBatchRunner
    {
        public static Task<JobOutcome[]> RunAsync(
            IReadOnlyList<string> jobIds,
            int limit,
            JobLookup lookup,
            CancellationToken cancellationToken = default)
        {
            return Scheduling.JobBatchScheduler.RunAsync(jobIds, limit, lookup, cancellationToken);
        }
    }
    ```

    ### `src/JobBatch.Core/Scheduling/JobBatchScheduler.cs`
    ```csharp
    using System;
    using System.Collections.Generic;
    using System.Threading;
    using System.Threading.Tasks;
    using JobBatch.Core.Contracts;

    namespace JobBatch.Core.Scheduling;

    internal static class JobBatchScheduler
    {
        public static async Task<JobOutcome[]> RunAsync(
            IReadOnlyList<string> jobIds,
            int limit,
            JobLookup lookup,
            CancellationToken cancellationToken)
        {
            ArgumentNullException.ThrowIfNull(jobIds);
            ArgumentNullException.ThrowIfNull(lookup);

            if (limit < 1)
            {
                throw new ArgumentOutOfRangeException(
                    nameof(limit),
                    limit,
                    "Limit must be greater than or equal to one.");
            }

            if (cancellationToken.IsCancellationRequested)
            {
                cancellationToken.ThrowIfCancellationRequested();
            }

            if (jobIds.Count == 0)
            {
                return [];
            }

            var state = new BatchState(jobIds, lookup, limit, cancellationToken);
            await state.RunCoreAsync().ConfigureAwait(false);
            return state.Complete();
        }

        private sealed class BatchState
        {
            private readonly IReadOnlyList<string>

## Assistant event 2

Recorded `legion/Qwen4-35B-A3B`, finish `unconfirmed`. Token counters from OpenCode are `{}`.
