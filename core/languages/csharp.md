# C# language pack

Applies when `.agentic/agentic.toml` lists `csharp`. The profile names the SDK version, the solution file, the check recipe, and any private NuGet feed. Rules hold for a single project and a multi-project solution. A check runs project-scoped first, then on the whole solution.

## Idioms (first-draft expectations)

- A closed set of cases is an `enum` when no case carries data. Otherwise it is a sealed record hierarchy, one record per case. The profile names a `closed` hierarchy or a library union when it requires one.
- An expected failure is a typed value or a named exception type, as the profile's contract says. A caller handles each failure case with an exhaustive `switch` and no discard arm.
- A programmer error throws `ArgumentException`, `InvalidOperationException`, or `ArgumentNullException`. Code never catches it to continue.
- Data is a `record` with `init` setters. A `required` member replaces a constructor that only copies arguments. `[SetsRequiredMembers]` hides a missing assignment, so it is a finding.
- A domain identifier has its own wrapper type. A raw `string`, `Guid`, or `int` identifier in new public code is a finding.
- Nullable reference types are on. `!` is a defect unless a comment names the invariant that holds. A `T?` result means absence is normal.
- Every async method ends in `Async` and takes a `CancellationToken`. Code never blocks on a task with `.Result`, `.Wait()`, or `GetAwaiter().GetResult()`. `async void` appears only in an event handler.
- A catch names a specific exception type. It never catches `Exception` to hide a failure. A boundary catches a foreign exception and returns the package's typed error.
- Code disposes every `IDisposable` it creates. A diagnostic about disposal is fixed, not suppressed.
- LINQ method chains express a transform. A loop appears when allocation or readability needs one.
- A public type has XML documentation. The summary states intent in one or two lines.
- A file holds one public type. A closed family of variants is the exception and shares one file.
- A project folder, project file, package id, and root namespace share one name.
- Central package management holds each package version in `Directory.Packages.props`. A `PackageReference` carries no version. Add a package with `dotnet add package` or its .NET 10 form `dotnet package add`. The harness asks before either one runs.
- `global.json` pins the SDK. The build sets `TargetFramework` and `LangVersion` once in `Directory.Build.props`.

## Checks

The profile's check recipe runs these in order, from the solution folder. Use the dev shell the profile names, so the SDK matches CI.

1. `dotnet build <solution>`. Warnings the profile lists as errors fail the build.
2. `dotnet test <solution> --no-build`
3. `dotnet format <solution> --verify-no-changes`

A new analyzer violation in a touched file is a stop. The profile names the files that hold the severity settings.

## Review items

- A `#pragma warning disable` or `[SuppressMessage]` without a one-line reason.
- A `<NoWarn>` in a project file that silences a warning the root settings keep on.
- A positional constructor call where the type offers an object initializer or a named factory.
- A cast, `as`, or `is` test that narrows a closed family and lets the other cases fall through.
- A public member that returns a foreign exception type or an untyped error string.
- A test that passes without the change it claims to cover.
- A public async method without a `CancellationToken` that it forwards.

## Security items

- A `PackageReference` with a floating version, a range, or a version outside central package management.
- A new package source, or a source mapping that lets a private package id resolve on a public feed. A near-miss package id is a typosquat.
- A script or CI step that sets a one-off source or package folder, such as `dotnet restore --source`, `--configfile`, `--packages`, `-p:RestoreSources`, `-p:NuGetPackageRoot`, `-p:RestoreConfigFile`, `-p:RestorePackagesPath`, `-p:RestoreAdditionalProjectSources`, or `-p:RestoreFallbackFolders`. The harness denies these in an agent session, in PascalCase or lowercase. A mixed-case spelling such as `RESTORESOURCES` is not matched. A script still needs review.
- A change to `NuGet.Config`, `Directory.Packages.props`, or a lock file without a manifest change that explains it. The diff names what moved, transitive packages included.
- A new or changed MSBuild file, target, or task that runs a command, downloads a file, or reads an environment variable. This covers `Directory.Build.props`, `Directory.Build.targets`, `*.csproj`, `*.targets`, and `*.props`.
- A new Roslyn analyzer or source generator reference. It runs code in the compiler at build time.
- A new or changed local tool in `.config/dotnet-tools.json`, or a `dotnet tool install` in a script or CI step without an exact `--version`.
- A script or CI step that restores or builds without the locked or pinned inputs the profile names.
- `BinaryFormatter`, `NetDataContractSerializer`, `TypeNameHandling` other than `None`, or a polymorphic deserializer that accepts a type name from the input.
- SQL text built from input with string concatenation or interpolation instead of parameters. A raw identifier needs an allowlist.
- `Process.Start`, `Assembly.Load`, `Activator.CreateInstance` on a name from input, or `unsafe` code, unless the plan names it.
- A certificate validation callback that always returns true, or a disabled TLS check.
- A secret, token, or connection string in a project file, `appsettings.json`, or a test fixture.
