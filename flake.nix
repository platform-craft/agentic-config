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
        # Pinned upstream rulesync CLI: fixed-output fetches, offline pnpm install, node wrapper. Tooling only.
        rulesync = pkgs.stdenv.mkDerivation (finalAttrs: {
          pname = "rulesync";
          version = "43.18.1";
          src = pkgs.fetchFromGitHub {
            owner = "dyoshikawa";
            repo = "rulesync";
            rev = "v${finalAttrs.version}";
            hash = "sha256-gIDYQFBpZ/jGVbG97sda/zNs21fiOSFLY1cfoXhwvuE=";
          };
          pnpmDeps = pkgs.fetchPnpmDeps {
            pname = finalAttrs.pname;
            inherit (finalAttrs) src;
            fetcherVersion = 5;
            hash = "sha256-9jKgy/u/A7Nd4/O5wtUluIxaAtBdbZqdXRS5NMqqU3U=";
          };
          nativeBuildInputs = [ pkgs.nodejs pkgs.pnpm pkgs.makeWrapper pkgs.pnpmConfigHook pkgs.pnpmBuildHook pkgs.writableTmpDirAsHomeHook ];
          installPhase = ''
            runHook preInstall
            install -d $out/lib/node_modules/rulesync $out/bin
            cp --recursive --no-dereference package.json dist node_modules $out/lib/node_modules/rulesync/
            makeWrapper ${pkgs.nodejs}/bin/node $out/bin/rulesync \
              --add-flags "$out/lib/node_modules/rulesync/dist/cli/index.js"
            runHook postInstall
          '';
          meta = {
            description = "Unified AI rules management CLI tool that generates configuration files for various AI development tools";
            homepage = "https://github.com/dyoshikawa/rulesync";
            license = pkgs.lib.licenses.mit;
            mainProgram = "rulesync";
          };
        });
      });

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
