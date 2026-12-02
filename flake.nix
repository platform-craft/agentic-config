{
  description = "agentic-director: permission engine, harness adapters and liveness stops for agent principals";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" "x86_64-darwin" "aarch64-darwin" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      project = (builtins.fromTOML (builtins.readFile ./pyproject.toml)).project;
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
      # rulesync arrives through overlays.default, the same overlay consumers apply to their own package set.
      packages = forAll (pkgs: {
        default = pkgs.python3Packages.buildPythonApplication {
          pname = project.name;
          version = project.version;
          pyproject = true;
          src = ./.;
          build-system = [ pkgs.python3Packages.uv-build ];
          dependencies = [ ];
          pythonImportsCheck = [ "agentic_director" ];
          meta = {
            description = project.description;
            mainProgram = "agentic-director";
          };
        };
      } // self.overlays.default pkgs pkgs);

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          # The package as consumers get it, built from this tree on each shell entry.
          packages = [ self.packages.${pkgs.stdenv.hostPlatform.system}.default self.packages.${pkgs.stdenv.hostPlatform.system}.rulesync pkgs.python3 pkgs.git pkgs.uv pkgs.ruff pkgs.mypy ];
        };
        # Consumer shell: python3 and git, plus the link hook; the consumer's own hook runs after ours.
        consumer = pkgs.mkShell {
          packages = [ pkgs.python3 pkgs.git self.packages.${pkgs.stdenv.hostPlatform.system}.rulesync ];
          shellHook = lib.consumerShellHook;
        };
      });
    };
}
