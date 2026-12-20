{
  description = "agentic-director: permission engine, harness adapters and liveness stops for agent principals";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  inputs.betterbench = {
    url = "github:GGZ14/BetterBench/a8269df081461ad1eb520660bbeaf259850614ca";
    flake = false;
  };
  inputs.qualitybench = {
    url = "github:launch80/QualityBench/8d23e2f45e99b9b62391d862d296dd82a913a5c0";
    flake = false;
  };
  # Pinned upstream Pi CLI: development and build tooling, never a runtime dependency.
  inputs.pi = {
    url = "github:earendil-works/pi/v1.10.0";
    flake = true;
  };

  outputs = { self, nixpkgs, betterbench, qualitybench, pi }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" "x86_64-darwin" "aarch64-darwin" ];
      # One package source: nixpkgs extended with overlays.default feeds packages and both dev shells alike.
      forAll = f: nixpkgs.lib.genAttrs systems (system: f (import nixpkgs { inherit system; overlays = [ self.overlays.default ]; }));
      # Pure drift gate for a consumer tree: the composer from this flake's own source checks <root>.
      # It reads no git and no network. The ambient clock reaches it twice: tier staleness warnings
      # and the refusal of a future as_of date. Neither turns a passing check into a failing one
      # (the clock only passes as_of dates), so a cached success stays valid and substitutes.
      harnessCheck = { pkgs, root }:
        pkgs.runCommand "agentic-harness-check" { }
          ''
            ${pkgs.python3}/bin/python3 ${self.outPath}/scripts/compose_harness.py --root ${root} --check
            touch $out
          '';
      # Runs in every consumer dev shell on entry: links .agentic/upstream through the unchanged
      # link_upstream.sh, then exports AGENTIC_UPSTREAM_LINKED only when that link resolves to this
      # flake's store path. Never exits and never returns non-zero, so a consumer's own shellHook
      # after it always runs. Only self.outPath is interpolated; self.devShells is never referenced.
      consumerShellHook = ''
        sh "${self.outPath}/scripts/link_upstream.sh" "${self.outPath}"
        unset AGENTIC_UPSTREAM_LINKED
        agentic_root=$(git rev-parse --show-toplevel 2>/dev/null) || agentic_root=""
        if [ -n "$agentic_root" ] && [ "$(readlink -f "$agentic_root/.agentic/upstream" 2>/dev/null)" = "${self.outPath}" ]; then
          export AGENTIC_UPSTREAM_LINKED=1
        fi
        unset agentic_root
        true
      '';
      lib = { inherit harnessCheck consumerShellHook; };
    in
    {
      inherit lib;
      overlays.default = import ./packages;
      # Both flake packages come through overlays.default, the same overlay consumers apply to their own package set.
      packages = forAll (pkgs: {
        default = pkgs.agentic-director;
        rulesync = pkgs.rulesync;
      });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          BETTERBENCH_NO_UPDATE_CHECK = "1";
          # The package as consumers get it, built from this tree on each shell entry.
          packages =
            let
              benchmark = pname: version: src: pkgs.python3Packages.buildPythonApplication {
                inherit pname version src;
                pyproject = true;
                build-system = [ pkgs.python3Packages.hatchling ];
                dependencies = [ pkgs.python3Packages.numpy ];
              };
            in [
              pkgs.agentic-director pkgs.rulesync pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
              pkgs.python3 pkgs.git pkgs.uv pkgs.ruff pkgs.mypy pkgs.librsvg
              (benchmark "betterbench" "26.12.2.2" betterbench)
              (benchmark "qualitybench" "0.4.0" qualitybench)
            ];
        };
        # Consumer shell: python3 and git, plus the link hook; the consumer's own hook runs after ours.
        consumer = pkgs.mkShell {
          packages = [ pkgs.python3 pkgs.git pkgs.rulesync ];
          shellHook = lib.consumerShellHook;
        };
        # Per-task benchmark shells: pinned Pi plus one task toolchain.
        bench-rust = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.rustc pkgs.cargo
          ];
        };
        bench-kotlin = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.kotlin pkgs.jdk21_headless
          ];
        };
        bench-dotnet = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git pkgs.dotnet-sdk_10
          ];
        };
        bench-python = pkgs.mkShell {
          packages = [
            pi.packages.${pkgs.stdenv.hostPlatform.system}.pi
            pkgs.python3 pkgs.git
          ];
        };
      });
    };
}
