using FeatureDag;

internal static class HiddenTests
{
    private static async Task<int> Main()
    {
        Emit("hard_cycle_diagnostic_path", CycleDiagnostic());
        Emit("soft_dependency_absent_tolerated", AbsentSoftDependency());
        Emit("aggregated_duplicate_and_missing", AggregatedSeal());
        Emit("reverse_disposal_on_cancel", await ReverseDisposal());
        Emit("bounded_channel_completion_on_error", await BoundedFailure());
        Emit("clean_activation_order", await CleanOrder());
        return 0;
    }

    private static void Emit(string name, (bool Passed, string Detail) result)
    {
        string detail = result.Detail.Replace('\n', ' ').Replace('\r', ' ');
        Console.WriteLine(
            result.Passed
                ? $"CHECK {name} PASS"
                : $"CHECK {name} FAIL {detail}");
    }

    private static (bool, string) CycleDiagnostic()
    {
        var pipeline = new ActivationPipeline();
        pipeline.Register(new FeatureDefinition("a", ["b"]));
        pipeline.Register(new FeatureDefinition("b", ["c"]));
        pipeline.Register(new FeatureDefinition("c", ["a"]));
        try
        {
            var result = pipeline.ResolveOrder();
            var diagnostic = result.Diagnostics.FirstOrDefault(
                item => item.Kind == DiagnosticKind.Cycle);
            if (diagnostic?.Path is null || diagnostic.Path.Count < 4)
            {
                return (false, "no cycle diagnostic with path");
            }

            var path = diagnostic.Path;
            bool named = new[] { "a", "b", "c" }.All(path.Contains);
            bool closed = path[0] == path[^1];
            return (named && closed, $"path={string.Join(",", path)} named={named} closed={closed}");
        }
        catch (Exception ex)
        {
            return (false, $"threw {ex.GetType().Name}: {ex.Message}");
        }
    }

    private static (bool, string) AbsentSoftDependency()
    {
        var pipeline = new ActivationPipeline();
        pipeline.Register(new FeatureDefinition("app", null, ["analytics"]));
        var result = pipeline.ResolveOrder();
        bool ok = result.IsValid && result.Order.SequenceEqual(["app"]);
        return (
            ok,
            $"valid={result.IsValid} order={string.Join(",", result.Order)} "
                + $"diagnostics={result.Diagnostics.Count}");
    }

    private static (bool, string) AggregatedSeal()
    {
        var pipeline = new ActivationPipeline();
        pipeline.Register(new FeatureDefinition("first", ["ghost"]));
        pipeline.Register(new FeatureDefinition("first"));
        pipeline.Register(new FeatureDefinition("third", ["phantom"]));
        var diagnostics = pipeline.Seal(DiagnosticMode.Aggregated);
        bool duplicate = diagnostics.Any(
            item => item.Kind == DiagnosticKind.DuplicateName);
        bool ghost = diagnostics.Any(
            item => item.Kind == DiagnosticKind.MissingHardDependency
                && item.Message.Contains("ghost", StringComparison.Ordinal));
        bool phantom = diagnostics.Any(
            item => item.Kind == DiagnosticKind.MissingHardDependency
                && item.Message.Contains("phantom", StringComparison.Ordinal));
        return (
            duplicate && ghost && phantom,
            $"count={diagnostics.Count} duplicate={duplicate} ghost={ghost} phantom={phantom}");
    }

    private static async Task<(bool, string)> ReverseDisposal()
    {
        using var source = new CancellationTokenSource();
        var log = new List<string>();
        var pipeline = new ActivationPipeline();
        pipeline.Register(new FeatureDefinition("one"));
        pipeline.Register(new FeatureDefinition("two"));
        pipeline.Register(new FeatureDefinition("three"));
        try
        {
            await pipeline.VerifyAsync(
                definition =>
                {
                    var feature = new TrackingFeature(definition.Name, log);
                    if (definition.Name == "two")
                    {
                        source.Cancel();
                    }

                    return feature;
                },
                source.Token);
            return (false, "verification did not cancel");
        }
        catch (OperationCanceledException)
        {
            bool ok = log.SequenceEqual(["two", "one"]);
            return (ok, $"disposed={string.Join(",", log)}");
        }
    }

    private static async Task<(bool, string)> BoundedFailure()
    {
        var sources = new List<IEnumerable<string>> { FailingSource() };
        var run = StageRunner.RunBoundedAsync(sources, 2);
        var winner = await Task.WhenAny(run, Task.Delay(TimeSpan.FromSeconds(3)));
        if (winner != run)
        {
            return (false, "consumer hung after producer failure");
        }

        try
        {
            await run;
            return (false, "producer failure was not observed");
        }
        catch (Exception ex)
        {
            return (true, ex.GetType().Name);
        }
    }

    private static async Task<(bool, string)> CleanOrder()
    {
        var pipeline = new ActivationPipeline();
        pipeline.Register(new FeatureDefinition("worker", ["app"]));
        pipeline.Register(new FeatureDefinition("app", ["db"]));
        pipeline.Register(new FeatureDefinition("db"));
        var diagnostics = pipeline.Seal(DiagnosticMode.First);
        var order = pipeline.ResolveOrder();
        var built = await pipeline.VerifyAsync(
            definition => new TrackingFeature(definition.Name, []));
        var names = built.Select(feature => feature.Name).ToArray();
        bool ok = diagnostics.Count == 0
            && order.IsValid
            && order.Order.SequenceEqual(["db", "app", "worker"])
            && names.SequenceEqual(["db", "app", "worker"]);
        return (
            ok,
            $"order={string.Join(",", order.Order)} built={string.Join(",", names)}");
    }

    private static IEnumerable<string> FailingSource()
    {
        yield return "first";
        throw new InvalidOperationException("producer boom");
    }

    private sealed class TrackingFeature(string name, List<string> log) : IFeature
    {
        public string Name { get; } = name;

        public void Dispose() => log.Add(Name);
    }
}
