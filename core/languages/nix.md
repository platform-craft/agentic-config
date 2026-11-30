# Nix language pack

Applies when `.agentic/agentic.toml` lists `nix`. This pack covers Nix expressions and NixOS modules.
Language-specific rules need a separate page because language selection loads each pack by name.
The profile names Nix and Nixpkgs versions, supported systems, selected outputs, host targets, and check commands.
The profile also names tool sources, resource limits, and runtime proof commands.
This pack grants no command permissions or deployment authority.

## Idioms (first-draft expectations)

- Use native upstream options before custom options. A second option tree that copies an upstream interface creates competing definitions.
- Reuse existing project constants and host data. Do not create another inventory for values the project already owns.
- Declare module options with suitable types, defaults, and descriptions. These declarations expose accepted values and disabled behavior.
- Use normal module merging for independent definitions. Conflicting values need an explicit decision, not an automatic override.
- Use `lib.mkDefault` for defaults that other definitions must override. Its priority preserves consumer choices.
- Use `lib.mkAfter` when list entries must follow other entries. Normal merging suffices when order does not matter.
- Justify each `lib.mkForce` against the requirement it serves. Its priority can discard another module's definition.
- Use `lib.mkIf` for conditional module configuration. It preserves module merging without forcing the full configuration too early.
- Keep imports independent of configuration values that depend on those imports. Otherwise, module evaluation can recurse indefinitely.
- Check values that lazy evaluation can leave unused. Evaluating one attribute does not check the whole configuration.
- Prefer pure evaluation with pinned sources. Ambient environment values and machine paths can make results differ between machines.
- Use the project's declared source pins as the source of truth. Report required impure evaluation and its reason.
- Do not infer permissions from host names, groups, topology, or file locations. The project's explicit policy owns those decisions.
- Keep fleet conventions and external shell policy in the profile. A reusable pack cannot assume either.
- For Git-backed flakes, ensure new source files are tracked before relying on evaluation. Untracked files can be absent from flake sources.

## Worked example

This NixOS module declares an opt-in example feature. It contributes one package through the native `environment.systemPackages` option.

```nix
{ config, lib, pkgs, ... }:
{
  options.example.enable = lib.mkOption {
    type = lib.types.bool;
    default = false;
    description = "Include the example command.";
  };

  config = lib.mkIf config.example.enable {
    environment.systemPackages = [ pkgs.hello ];
  };
}
```

With `example.enable = true`, this module contributes `pkgs.hello` to the package list.
With the default `false`, this module contributes no packages. Other modules can still contribute packages.
The example shows module structure, not captured evaluation, build, or runtime evidence.

## Checks

The profile selects commands for its pinned tools and targets. Do not guess missing commands, host targets, or resource limits.

1. Run the profile's formatter and analysis checks on changed files. These checks inspect source, not running services.
2. Evaluate affected outputs for the selected systems and hosts. Evaluation checks only values that the selected expressions force.
3. Check enabled and disabled module configurations. Check default values and conflicting definitions where the change affects merging.
4. Run the profile's dry-run command when required. Report its tool version and meaning because dry-run behavior differs between tools.
5. Build the selected outputs when required. A successful build does not prove activation or service health.
6. Use the profile's runtime proof command for runtime claims. Evaluation, dry-runs, and builds do not replace captured runtime output.

Start with affected outputs to bound work. Run broader checks, including `nix flake check`, when the profile requires them.
A dry-run reports planned work within that command's scope. It does not prove a successful build or activation.

Import-from-derivation can invoke builders during evaluation. Do not describe all evaluation as build-free or without side effects.
Keep evaluation, dry-run, build, activation, and runtime results separate in reports. Each result proves a different claim.

No check result authorizes activation, switching, deployment, or privilege changes.

## Review items

- Custom options that repeat an upstream interface instead of configuring it.
- Repeated constants or host inventories that compete with existing project data.
- Missing option types, defaults, or descriptions that hide accepted values.
- Conditional definitions that recurse through `config`, or imports that require their own configuration.
- Lazy values that the reported evaluation never forces.
- Conflicting definitions, unjustified `lib.mkForce`, or ordering requirements left to normal list merging.
- Disabled configurations that still contribute settings intended only for the enabled case.
- Machine paths, environment reads, or source pins that disagree with the project's declared inputs.
- Git-backed flake sources that omit new files because those files remain untracked.
- Host or file naming conventions treated as permission, without explicit project policy.
- Broad checks that exceed the profile's targets or resource limits.
- Evaluation or build results presented as proof of running services.

## Security items

- Keep plaintext secrets out of Nix expressions, derivations, generated store files, and logs. Store contents can be readable by others.
- Use the project's existing runtime secret mechanism. Refer to its runtime path without reading the secret into a Nix value.
- Review file interpolation and generated text for secret copies. A path reference can copy content into the store.
- Review new fetchers, source URLs, and fixed-output hashes. A hash fixes content but does not establish who supplied it.
- Review flake inputs and lockfile changes within authorized scope. Locked inputs pin sources but do not make those sources trustworthy.
- Review substituters and trusted public keys within authorized scope. Added trust can admit outputs from another builder.
- Review import-from-derivation and impure evaluation for builds, network access, and machine dependencies before running checks.
- Quote shell arguments and escape untrusted interpolation in embedded scripts. Nix string escaping does not replace shell quoting.
- Review shell expansions and generated commands in their execution context. Use existing argument-escaping helpers where appropriate.
- Review changes to users, privileges, firewall settings, and remote access against explicit requirements. File placement grants no authority.
- Keep activation and deployment separate from validation. Neither a passing check nor a host target grants permission to change systems.
