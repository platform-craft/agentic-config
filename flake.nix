{
  description = "agentic-director: permission engine, harness adapters and liveness stops for agent principals";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" "x86_64-darwin" "aarch64-darwin" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      project = (builtins.fromTOML (builtins.readFile ./pyproject.toml)).project;
    in
    {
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
      });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          # The package as consumers get it, built from this tree on each shell entry.
          packages = [ self.packages.${pkgs.stdenv.hostPlatform.system}.default pkgs.python3 pkgs.git pkgs.uv pkgs.ruff pkgs.mypy ];
        };
      });
    };
}
