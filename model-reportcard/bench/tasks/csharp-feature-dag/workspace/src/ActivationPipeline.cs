namespace FeatureDag;

/// <summary>Registers, validates, orders, and verifies a feature activation DAG.</summary>
public sealed class ActivationPipeline
{
    private readonly List<FeatureDefinition> _definitions = [];
    private readonly List<Diagnostic> _diagnostics = [];

    /// <summary>Diagnostics collected by the most recent seal operation.</summary>
    public IReadOnlyList<Diagnostic> Diagnostics => _diagnostics;

    /// <summary>Add one feature declaration to the graph.</summary>
    public void Register(FeatureDefinition definition) => _definitions.Add(definition);

    /// <summary>Validate all registrations with the requested diagnostic mode.</summary>
    public IReadOnlyList<Diagnostic> Seal(DiagnosticMode mode)
    {
        _diagnostics.Clear();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var known = new HashSet<string>(StringComparer.Ordinal);
        foreach (var definition in _definitions)
        {
            known.Add(definition.Name);
        }

        foreach (var definition in _definitions)
        {
            if (!seen.Add(definition.Name))
            {
                _diagnostics.Add(new Diagnostic(
                    DiagnosticKind.DuplicateName,
                    $"duplicate feature: {definition.Name}",
                    [definition.Name]));
                // Seed defect: returns even when the caller asked for aggregation.
                return _diagnostics;
            }

            foreach (var dependency in definition.HardDependsOn ?? [])
            {
                if (known.Contains(dependency))
                {
                    continue;
                }

                _diagnostics.Add(new Diagnostic(
                    DiagnosticKind.MissingHardDependency,
                    $"{definition.Name} needs absent hard dependency {dependency}",
                    [definition.Name, dependency]));
                // Seed defect: returns even when the caller asked for aggregation.
                return _diagnostics;
            }
        }

        return _diagnostics;
    }

    /// <summary>Resolve a stable topological order of every registered feature.</summary>
    public OrderResult ResolveOrder()
    {
        var byName = new Dictionary<string, FeatureDefinition>(StringComparer.Ordinal);
        foreach (var definition in _definitions)
        {
            byName[definition.Name] = definition;
        }

        var state = new Dictionary<string, int>(StringComparer.Ordinal);
        var order = new List<string>();
        var diagnostics = new List<Diagnostic>();
        foreach (var name in byName.Keys.Order(StringComparer.Ordinal))
        {
            Visit(name, new List<string>());
        }

        return new OrderResult(order, diagnostics);

        void Visit(string name, List<string> stack)
        {
            state.TryGetValue(name, out int status);
            if (status == 2)
            {
                return;
            }

            if (status == 1)
            {
                throw new InvalidOperationException("dependency cycle detected");
            }

            state[name] = 1;
            stack.Add(name);
            var definition = byName[name];
            foreach (var dependency in definition.HardDependsOn ?? [])
            {
                if (!byName.ContainsKey(dependency))
                {
                    diagnostics.Add(new Diagnostic(
                        DiagnosticKind.MissingHardDependency,
                        $"{name} needs absent hard dependency {dependency}",
                        [name, dependency]));
                    continue;
                }

                Visit(dependency, stack);
            }

            foreach (var dependency in definition.SoftDependsOn ?? [])
            {
                if (!byName.ContainsKey(dependency))
                {
                    diagnostics.Add(new Diagnostic(
                        DiagnosticKind.MissingHardDependency,
                        $"{name} needs absent hard dependency {dependency}",
                        [name, dependency]));
                    continue;
                }

                Visit(dependency, stack);
            }

            stack.RemoveAt(stack.Count - 1);
            state[name] = 2;
            order.Add(name);
        }
    }

    /// <summary>Construct every feature in resolved order with a factory.</summary>
    public async Task<IReadOnlyList<IFeature>> VerifyAsync(
        Func<FeatureDefinition, IFeature> factory,
        CancellationToken token = default)
    {
        var result = ResolveOrder();
        if (!result.IsValid)
        {
            throw new InvalidOperationException("feature order has diagnostics");
        }

        var built = new List<IFeature>();
        try
        {
            foreach (var name in result.Order)
            {
                token.ThrowIfCancellationRequested();
                var definition = _definitions.Last(item => item.Name == name);
                built.Add(factory(definition));
            }

            await Task.Yield();
            token.ThrowIfCancellationRequested();
            return built;
        }
        catch (OperationCanceledException)
        {
            throw;
        }
    }
}
