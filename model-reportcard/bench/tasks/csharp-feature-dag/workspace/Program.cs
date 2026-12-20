using FeatureDag;

namespace FeatureDagApp;

internal static class Program
{
    private static int Main()
    {
        var pipeline = new ActivationPipeline();
        pipeline.Register(new FeatureDefinition("db"));
        pipeline.Register(new FeatureDefinition("app", ["db"]));
        var diagnostics = pipeline.Seal(DiagnosticMode.First);
        var order = pipeline.ResolveOrder();
        var built = pipeline.VerifyAsync(
            definition => new SmokeFeature(definition.Name)).GetAwaiter().GetResult();
        var names = built.Select(feature => feature.Name).ToArray();
        bool ok = diagnostics.Count == 0
            && order.IsValid
            && order.Order.SequenceEqual(["db", "app"])
            && names.SequenceEqual(["db", "app"]);
        Console.WriteLine(ok ? "PUBLIC SMOKE PASS" : "PUBLIC SMOKE FAIL");
        return ok ? 0 : 1;
    }

    private sealed class SmokeFeature(string name) : IFeature
    {
        public string Name { get; } = name;

        public void Dispose()
        {
        }
    }
}
