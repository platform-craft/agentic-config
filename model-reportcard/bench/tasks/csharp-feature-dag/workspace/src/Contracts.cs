namespace FeatureDag;

/// <summary>Kinds of problems a feature graph can report.</summary>
public enum DiagnosticKind
{
    /// <summary>A hard dependency cycle prevents a topological order.</summary>
    Cycle,

    /// <summary>A declared hard dependency has no registered feature.</summary>
    MissingHardDependency,

    /// <summary>Two registrations use the same feature name.</summary>
    DuplicateName,
}

/// <summary>How much diagnostic detail a seal operation collects.</summary>
public enum DiagnosticMode
{
    /// <summary>Stop at the first diagnostic.</summary>
    First,

    /// <summary>Collect every diagnostic from every feature.</summary>
    Aggregated,
}

/// <summary>One problem found while validating or ordering features.</summary>
public sealed record Diagnostic(
    DiagnosticKind Kind,
    string Message,
    IReadOnlyList<string>? Path = null);

/// <summary>One feature declaration with hard and optional soft dependencies.</summary>
public sealed record FeatureDefinition(
    string Name,
    IReadOnlyList<string>? HardDependsOn = null,
    IReadOnlyList<string>? SoftDependsOn = null);

/// <summary>One constructed, disposable feature instance.</summary>
public interface IFeature : IDisposable
{
    /// <summary>The registered name of the feature.</summary>
    string Name { get; }
}

/// <summary>The result of a dependency order resolution.</summary>
public sealed record OrderResult(
    IReadOnlyList<string> Order,
    IReadOnlyList<Diagnostic> Diagnostics)
{
    /// <summary>Whether no diagnostic blocked the order.</summary>
    public bool IsValid => Diagnostics.Count == 0;
}
